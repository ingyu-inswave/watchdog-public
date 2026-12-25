"""화면 보내기 — 보낼 곳 목록(`screensend.dests`, `GET /screensend/dests`, 이슈 #20110 작업 2).

읽기만 한다. 대화 행·세션 행은 `tracker` 로 직접 넣고, 살아 있는 목록(`agents`)은 `sessionchat_data.live` 꼴로 준다.
"""
import datetime
import json
import urllib.request

import pytest

import config
import repos
import screensend
import secretary
import secretary_ledger
import sessionchat
import sessionchat_data as sd
import team_fixture
import tracker
from helpers import LiveConsole

NOW = datetime.datetime(2026, 12, 8, 18, 0, 0)
SELF = "selfrepo"
SID_A = "aaaaaaaa-1111-4222-8333-444444444444"
SID_B = "bbbbbbbb-1111-4222-8333-444444444444"
SID_C = "cccccccc-1111-4222-8333-444444444444"
LONG = "서버가 또 죽었다 확인해 줘"          # 10자 이상


@pytest.fixture(autouse=True)
def _self_repo(monkeypatch):
    monkeypatch.setattr(config, "SELF_REPO", (SELF, ""))
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "dflt")


def _field(conn, name="사이트", *, repo="x", sid=SID_A, bg="b0000001", tags="기술지원", state="open"):
    """기술지원 이슈 하나(세션 행 하나, `sid` 가 빈 글이면 세션 없음) → 번호."""
    iid = tracker.create(conn, f"[기술지원] 2026-12-05 {name}", size="S",
                         tags=f"{tags},repo:{repo}" if repo else tags)
    if sid:
        tracker.add_session(conn, iid, f"i{iid}x1", claude_sid=sid, bg_id=bg)
    if state != "open":
        tracker.update(conn, iid, state=state)
    return iid


def _say(conn, iid, text, *, sid=SID_A, state="sent", created="2026-12-08T10:00:00"):
    cid = tracker.add_session_chat(conn, iid, sid, f"m{iid}-{created}-{text[:3]}", "socket", text, [], state=state)
    conn.execute("UPDATE issue_session_chat SET created=?, updated=? WHERE id=?", (created, created, cid))
    conn.commit()
    return cid


def _dests(conn, **kw):
    kw.setdefault("agents", {})
    kw.setdefault("now", NOW)
    return screensend.dests(conn, **kw)


def test_default_is_last_screen_send_even_if_another_field_is_newer(conn):
    a, b = _field(conn, "가", sid=SID_A, bg="b0000001"), _field(conn, "나", sid=SID_B, bg="b0000002")
    _say(conn, a, screensend.HEAD + " " + LONG, sid=SID_A, created="2026-12-07T09:00:00")
    _say(conn, b, LONG + " 손으로 보낸 글", sid=SID_B, created="2026-12-08T09:00:00")
    d = _dests(conn)
    assert d["default"] == f"field:{a}"
    assert [f["iid"] for f in d["fields"]] == [b, a]          # 마지막 글이 새것부터


def test_default_falls_back_to_self_repo_field_with_newest_chat(conn):
    a = _field(conn, "가", repo=SELF, sid=SID_A, bg="b0000001")
    b = _field(conn, "나", repo=SELF, sid=SID_B, bg="b0000002")
    other = _field(conn, "다", repo="elsewhere", sid=SID_C, bg="b0000003")
    _say(conn, a, LONG, sid=SID_A, created="2026-12-07T09:00:00")
    _say(conn, b, LONG, sid=SID_B, created="2026-12-08T09:00:00")
    _say(conn, other, LONG, sid=SID_C, created="2026-12-08T09:30:00")
    d = _dests(conn)
    assert d["default"] == f"field:{b}"                       # 다른 저장소가 더 새것이어도 관제소 저장소 안에서
    assert d["repo"] == SELF


def test_default_is_new_when_the_self_repo_has_no_field(conn):
    assert _dests(conn)["default"] == "new"
    other = _field(conn, "다", repo="elsewhere")
    _say(conn, other, LONG)
    assert _dests(conn)["default"] == "new"                   # 관제소 저장소 기술지원이 없다


def test_new_issue_repo_does_not_ask_the_issue_judgment(conn, monkeypatch):
    """받은 요청의 저장소는 관제소 저장소뿐이다 — 모르면 「안 정함」(빈 키)이고 이슈 없는 판정(`repos.repo_key_for(conn)`)을 묻지 않는다
    (이슈 #20179 판 2)."""
    config.SELF_REPO = ("", "")
    real = screensend.repos.repo_key_for
    monkeypatch.setattr(screensend.repos, "repo_key_for", lambda c, issue_id=None: "zz" if issue_id is None else real(c, issue_id))
    assert _dests(conn)["repo"] == ""
    config.SELF_REPO = (SELF, "")
    assert _dests(conn)["repo"] == SELF


def test_default_is_none_when_no_self_repo_is_registered(conn):
    """관제소 저장소를 안 둔 콘솔(팀원)의 새 이슈는 그 콘솔의 제품 저장소에 선다 — 한 번 눌러 거기에 이슈와 세션이 생기지 않게 기본값을 비운다."""
    config.SELF_REPO = ("", "")                               # autouse 의 monkeypatch 가 되돌린다
    d = _dests(conn)
    assert d["default"] is None and d["repo"] == ""           # 관제소 저장소를 모르면 새 이슈는 「안 정함」(#20179 판 2)
    mine = _field(conn, "가", repo=SELF)
    _say(conn, mine, LONG)
    d = _dests(conn)
    assert d["default"] is None and [f["iid"] for f in d["fields"]] == [mine]
    _say(conn, mine, screensend.HEAD + " " + LONG)            # 이 기능으로 보낸 곳이 있으면 거기다
    assert _dests(conn)["default"] == f"field:{mine}"


def test_picking_here_does_not_become_the_default(conn):
    a = _field(conn, "가", repo=SELF)
    plain = tracker.create(conn, "보통 이슈", size="M")
    tracker.add_session(conn, plain, "p1", claude_sid=SID_B, bg_id="b0000009")
    _say(conn, a, LONG, created="2026-12-06T09:00:00")
    _say(conn, plain, screensend.HEAD + " " + LONG, sid=SID_B, created="2026-12-08T09:00:00")
    other = _field(conn, "나", repo="elsewhere", sid=SID_C, bg="b0000003")
    _say(conn, other, screensend.HEAD + " " + LONG, sid=SID_C, created="2026-12-05T09:00:00")
    d = _dests(conn, agents=sd.live(sid=SID_B, bg="b0000009"), here=plain)
    assert d["default"] == f"field:{other}"                   # 보통 이슈에 보낸 것은 기억에 안 든다
    assert d["here"]["iid"] == plain


def test_default_skips_a_newer_send_to_an_open_field_without_a_session(conn):
    """가장 새 글머리 행의 기술지원이 세션을 못 풀어 목록 밖이면, 그 앞의 목록 안 기록을 쓴다(다른 저장소여도)."""
    a = _field(conn, "가", repo="elsewhere", sid=SID_A, bg="b0000001")
    b = _field(conn, "나", repo="elsewhere", sid="", bg="b0000002")
    tracker.add_session(conn, b, "x1", claude_sid="", bg_id="b0000002")     # agents=None 이면 못 푼다
    c = _field(conn, "다", repo=SELF, sid=SID_C, bg="b0000003")
    _say(conn, a, screensend.HEAD + " " + LONG, sid=SID_A, created="2026-12-06T09:00:00")
    _say(conn, b, screensend.HEAD + " " + LONG, sid=SID_B, created="2026-12-08T09:00:00")
    d = _dests(conn, agents=None)
    assert [f["iid"] for f in d["fields"]] == [a, c]          # 보낸 글이 있는 쪽이 앞
    assert d["default"] == f"field:{a}"


def test_failed_and_withdrawn_rows_are_not_remembered(conn):
    a, b = _field(conn, "가", sid=SID_A, bg="b0000001"), _field(conn, "나", sid=SID_B, bg="b0000002")
    _say(conn, a, screensend.HEAD + " " + LONG, sid=SID_A, created="2026-12-06T09:00:00")
    _say(conn, b, screensend.HEAD + " " + LONG, sid=SID_B, state="failed", created="2026-12-07T09:00:00")
    _say(conn, b, screensend.HEAD + " " + LONG, sid=SID_B, state="withdrawn", created="2026-12-08T09:00:00")
    d = _dests(conn)
    assert d["default"] == f"field:{a}"
    row_b = next(f for f in d["fields"] if f["iid"] == b)
    assert (row_b["last"], row_b["quote"]) == ("", "")        # 안 간 글은 마지막으로 보낸 때도 인용도 아니다
    assert [f["iid"] for f in d["fields"]] == [a, b]


def test_every_sid_in_the_list_is_one_the_send_accepts(conn):
    """목록이 고른 세션을 보내기(`sessionchat._check_sid`)가 거절하면 창이 늘 실패한다 — 산 것, 멈춘 것, 목록으로만 풀리는 것."""
    live = sd.live()
    bg = next(iter(live))
    ids = [_field(conn, "멈춤", sid=SID_A, bg="b0000001"), _field(conn, "산 것", sid=sd.SID, bg=bg), _field(conn, "목록으로만", sid=SID_C, bg=bg)]
    conn.execute("UPDATE issue_session SET claude_sid='' WHERE issue_id=?", (ids[2],))
    plain = tracker.create(conn, "보통 이슈", size="S")
    tracker.add_session(conn, plain, f"i{plain}x1", claude_sid=sd.SID, bg_id=bg)
    d = _dests(conn, agents=live, here=plain)
    rows = d["fields"] + [d["here"]]
    assert {r["iid"] for r in rows} == {*ids, plain}
    for r in rows:
        assert sessionchat._check_sid(conn, r["iid"], r["sid"], live, "")[1] is None, r


def test_closed_field_and_field_without_session_are_left_out(conn):
    ok = _field(conn, "열림")
    _field(conn, "닫힘", state="done", sid=SID_B, bg="b0000002")
    _field(conn, "세션없음", sid="")
    plain = tracker.create(conn, "기술지원 아님", size="S", tags="repo:x")
    tracker.add_session(conn, plain, "p1", claude_sid=SID_C, bg_id="b0000003")
    assert [f["iid"] for f in _dests(conn)["fields"]] == [ok]


def test_short_replies_are_not_quoted(conn):
    a = _field(conn)
    _say(conn, a, screensend.HEAD + "\n" + LONG + "\n둘째 줄", created="2026-12-08T09:00:00")
    _say(conn, a, "1.", created="2026-12-08T10:00:00")
    _say(conn, a, "응", created="2026-12-08T11:00:00")
    f = _dests(conn)["fields"][0]
    assert f["quote"] == LONG                                 # 글머리와 둘째 줄은 안 나온다
    assert f["last"] == "11:00"                               # 짧은 답도 마지막 보낸 때에는 든다


def test_quote_is_first_line_cut_at_80(conn):
    a = _field(conn)
    _say(conn, a, "가" * 120 + "\n뒷줄")
    assert _dests(conn)["fields"][0]["quote"] == "가" * 80


def test_last_is_clock_today_and_date_otherwise(conn):
    a, b, c = (_field(conn, n, sid=s, bg=g) for n, s, g in
               (("가", SID_A, "b0000001"), ("나", SID_B, "b0000002"), ("다", SID_C, "b0000003")))
    _say(conn, a, LONG, sid=SID_A, created="2026-12-08T17:36:09")
    _say(conn, b, LONG, sid=SID_B, created="2026-12-07T17:31:00")
    f = {x["iid"]: x for x in _dests(conn)["fields"]}
    assert f[a]["last"] == "17:36" and f[b]["last"] == "12-07 17:31"
    assert f[c]["last"] == "" and f[c]["quote"] == ""         # 보낸 글이 없다
    assert [x["iid"] for x in _dests(conn)["fields"]] == [a, b, c]     # 없는 것은 뒤


def test_field_row_carries_name_repo_and_sid(conn):
    a = _field(conn, "관제소2", repo="rr")
    f = _dests(conn)["fields"][0]
    assert (f["name"], f["repo"], f["sid"], f["team"]) == ("관제소2", "rr", SID_A, False)
    assert tracker.get(conn, a)["title"].endswith("관제소2")


def test_field_sid_prefers_live_session_over_newest_round(conn):
    a = _field(conn, sid=SID_A, bg="b0000001")
    tracker.add_session(conn, a, f"i{a}x2", claude_sid=SID_B, bg_id="b0000002")
    conn.execute("UPDATE issue_session SET created='2026-12-01T00:00:00' WHERE claude_sid=?", (SID_A,))
    conn.execute("UPDATE issue_session SET created='2026-12-02T00:00:00' WHERE claude_sid=?", (SID_B,))
    conn.commit()
    assert _dests(conn)["fields"][0]["sid"] == SID_B                         # 산 세션이 없으면 가장 새 회차
    assert _dests(conn, agents=sd.live(sid=SID_A, bg="b0000001"))["fields"][0]["sid"] == SID_A


def test_here_needs_a_live_session_and_is_null_for_a_field_issue(conn):
    plain = tracker.create(conn, "보통 이슈", size="M")
    tracker.add_session(conn, plain, "p1", claude_sid=SID_B, bg_id="b0000009")
    live = sd.live(sid=SID_B, bg="b0000009")
    assert _dests(conn, here=plain)["here"] is None                          # 산 세션 없음
    h = _dests(conn, agents=live, here=plain)["here"]
    assert h == {"iid": plain, "title": "보통 이슈", "sid": SID_B, "team": False}
    field = _field(conn)
    assert _dests(conn, agents=sd.live(), here=field)["here"] is None        # 기술지원은 묶음에 한 번만
    assert _dests(conn, agents=live, here=999999)["here"] is None            # 없는 이슈


def _secretary(conn, *, sid=SID_A, bg="b0000001", repo=""):
    """열린 조수 이슈(세션 행 하나) → 번호."""
    key = repo or repos.NO_REPO
    iid = tracker.create(conn, secretary.title_for(conn, key), tags=repos.with_tag(secretary_ledger.TAG, key), size="S")
    tracker.add_session(conn, iid, f"i{iid}x1", claude_sid=sid, bg_id=bg)
    return iid


def test_the_secretary_is_a_row_not_here(conn):
    """조수(#20111 결정 56)는 보낼 곳 목록의 줄이다 — 그 이슈를 보고 있어도 「지금 보는 이슈」로 따로 서지 않는다. 세대가 둘이면 산 새 세대다."""
    iid = tracker.create(conn, secretary.title_for(conn, repos.NO_REPO), tags=repos.with_tag(secretary_ledger.TAG, repos.NO_REPO), size="S")
    tracker.add_session(conn, iid, f"i{iid}x1", claude_sid=SID_A, bg_id="b0000001")
    tracker.add_session(conn, iid, f"i{iid}x2", claude_sid=SID_B, bg_id="b0000002")
    live = {**sd.live(sid=SID_A, bg="b0000001"), **sd.live(sid=SID_B, bg="b0000002")}
    d = _dests(conn, agents=live, here=iid)
    assert d["here"] is None and [(f["iid"], f["sid"], f["name"]) for f in d["fields"]] == [(iid, SID_B, secretary.NAME)]
    assert d["default"] == f"field:{iid}"


def test_dests_secretary_first_and_default(conn):
    """열린 조수는 목록 첫 줄이고, 이 기능으로 보낸 곳이 없으면 기본값이다 — 관제소 저장소 기술지원(②)보다 앞선다. 닫힌 조수는 안 선다."""
    a = _field(conn, "가", repo=SELF, sid=SID_B, bg="b0000002")
    _say(conn, a, LONG, sid=SID_B, created="2026-12-08T09:00:00")
    sec = _secretary(conn, sid=SID_A, bg="b0000001")
    d = _dests(conn)
    assert [f["iid"] for f in d["fields"]] == [sec, a]        # 보낸 글이 없어도 조수가 앞
    assert d["fields"][0]["name"] == secretary.NAME and d["fields"][0]["sid"] == SID_A
    assert [f["sec"] for f in d["fields"]] == [True, False]   # 창이 조수 줄을 따로 그리는 표식
    assert d["default"] == f"field:{sec}"
    config.SELF_REPO = ("", "")                               # 관제소 저장소가 없는 콘솔도 조수는 기본값이다
    assert _dests(conn)["default"] == f"field:{sec}"
    tracker.update(conn, sec, state="done")
    config.SELF_REPO = (SELF, "")
    d = _dests(conn)
    assert [f["iid"] for f in d["fields"]] == [a] and d["default"] == f"field:{a}"


def test_dests_last_sent_wins(conn):
    """마지막에 이 기능으로 보낸 곳이 있으면 그것이 기본값이다 — 조수는 첫 줄에 남는다. 조수에게 보낸 것도 기억에 든다. 담당자는 늘 이긴다."""
    a = _field(conn, "가", repo="elsewhere", sid=SID_B, bg="b0000002")
    sec = _secretary(conn, sid=SID_A, bg="b0000001")
    _say(conn, a, screensend.HEAD + " " + LONG, sid=SID_B, created="2026-12-07T09:00:00")
    d = _dests(conn)
    assert d["default"] == f"field:{a}" and [f["iid"] for f in d["fields"]] == [sec, a]
    _say(conn, sec, screensend.HEAD + " " + LONG, sid=SID_A, created="2026-12-08T09:00:00")
    assert _dests(conn)["default"] == f"field:{sec}"
    _say(conn, a, screensend.HEAD + " " + LONG, sid=SID_B, created="2026-12-08T10:00:00")
    d = _dests(conn)
    assert d["default"] == f"field:{a}" and d["fields"][0]["iid"] == sec     # 보낸 때가 새것이어도 조수가 첫 줄


def test_two_secretaries_first_row_is_the_console_one(conn):
    """조수가 저장소마다 서면 받는 곳 첫 줄은 「전체」의 조수 — 관제소(`watchdog`) 조수다(#20243 20243.2 기본값). 볼 것은 세지 않는다."""
    edge = _secretary(conn, sid=SID_B, bg="b0000002", repo="edge")
    none = _secretary(conn, sid="5e000000-0000-4000-8000-000000000009", bg="b0000009")
    _say(conn, edge, LONG, sid=SID_B, created="2026-12-08T09:00:00")
    assert _dests(conn)["fields"][0]["iid"] == edge            # 관제소 조수가 없으면 최근 사람 글이 있는 조수
    wd = _secretary(conn, sid=SID_A, bg="b0000001", repo="watchdog")
    d = _dests(conn)
    assert d["fields"][0]["iid"] == wd and [f["sec"] for f in d["fields"]] == [True]
    assert none not in [f["iid"] for f in d["fields"]]


def test_agents_failure_still_lists_fields_with_known_sids(conn):
    a = _field(conn)
    no_sid = _field(conn, "미확인", sid="", state="open")
    tracker.add_session(conn, no_sid, "x1", claude_sid="", bg_id="b0000007")     # 살아 있는 목록 없이는 못 푼다
    d = _dests(conn, agents=None, here=a)
    assert [f["iid"] for f in d["fields"]] == [a]
    assert d["fields"][0]["sid"] == SID_A and d["here"] is None


def test_team_flags_follow_the_number_range(conn):
    team_fixture.joined(conn)
    team_fixture.team_issue(conn, 150, title="[기술지원] 2026-12-05 팀 사이트", tags="기술지원,repo:x", state="open")
    tracker.add_session(conn, 150, "t1", claude_sid=SID_A, bg_id="b0000001")
    personal = _field(conn, "개인", sid=SID_B, bg="b0000002")
    f = {x["iid"]: x for x in _dests(conn)["fields"]}
    assert f[150]["team"] is True and f[personal]["team"] is False
    assert _dests(conn)["new_team"] is False
    repos.add(conn, "tr", github="own/tr", base="main")
    conn.execute("UPDATE repo SET team=1, enabled=1 WHERE key='tr'")
    conn.commit()
    config.SELF_REPO = ("tr", "")
    assert _dests(conn)["new_team"] is True                                   # 새 이슈는 관제소 저장소 태그로 팀 판정


def test_launch_text_comes_from_the_launch_defaults(conn):
    tracker.setting_set(conn, "launch.model", "opus")
    tracker.setting_set(conn, "launch.effort", "high")
    assert _dests(conn)["launch"] == "opus · high"
    tracker.setting_set(conn, "launch.effort", "-")
    assert _dests(conn)["launch"] == "opus"


def test_issue_count_does_not_drive_the_query_count(conn):
    """대화 행·세션 행을 이슈마다 따로 읽지 않는다 — 이슈가 둘일 때와 여덟일 때 `issue_session_chat`·`issue_session` 질의 수가 같다."""
    def run(n):
        for i in range(n):
            iid = _field(conn, f"s{i}", sid=f"{i:08x}-1111-4222-8333-444444444444", bg=f"c{i:07x}")
            _say(conn, iid, LONG, sid=f"{i:08x}-1111-4222-8333-444444444444")
        seen = []
        conn.set_trace_callback(lambda sql: seen.append(sql))
        try:
            _dests(conn)
        finally:
            conn.set_trace_callback(None)
        return sum(("issue_session_chat" in s) + ("issue_session " in s or "issue_session\n" in s) for s in seen)
    few = run(2)
    many = run(6)
    assert few == many > 0


def test_route_returns_json_no_store_and_writes_nothing(conn):
    a = _field(conn)
    _say(conn, a, LONG)
    before = [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("issue_log", "issue_session_chat", "issue_session", "issue_task")]
    with LiveConsole() as c:
        with urllib.request.urlopen(c.base + "/screensend/dests") as r:
            assert r.status == 200
            assert r.headers["Cache-Control"] == "no-store"
            assert "application/json" in r.headers["Content-Type"]
            body = json.loads(r.read().decode("utf-8"))
        assert {"fields", "here", "default", "repo", "new_team", "launch"} <= set(body)
        assert body["here"] is None and [f["iid"] for f in body["fields"]] == [a]
        for bad in ("iid=zzz", "iid=-1", "iid=", "iid=99999999999999999999"):
            with urllib.request.urlopen(c.base + "/screensend/dests?" + bad) as r:
                assert r.status == 200 and json.loads(r.read().decode("utf-8"))["here"] is None
    after = [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
             for t in ("issue_log", "issue_session_chat", "issue_session", "issue_task")]
    assert after == before


def test_route_passes_iid_and_live_agents_to_here(conn, monkeypatch):
    import console
    plain = tracker.create(conn, "보통 이슈", size="M")
    tracker.add_session(conn, plain, "p1", claude_sid=SID_B, bg_id="b0000009")
    monkeypatch.setattr(console, "_agents_shown", lambda: (sd.live(sid=SID_B, bg="b0000009"), ""))
    with LiveConsole() as c:
        with urllib.request.urlopen(f"{c.base}/screensend/dests?iid={plain}") as r:
            body = json.loads(r.read().decode("utf-8"))
    assert body["here"] == {"iid": plain, "title": "보통 이슈", "sid": SID_B, "team": False}


def test_launch_text_names_the_model_that_really_launches(monkeypatch, tmp_path):
    """저장값이 API 모델이어도 「구동기」가 claude 면 실제로 뜨는 것을 말한다(이슈 #20644)."""
    import defaults
    import driver
    import helpers
    helpers.fake_driver(monkeypatch, tmp_path)
    import fakedrv_core
    monkeypatch.setattr(fakedrv_core, "MODELS", driver.Models(("fake-small", "fake-big"), ("low", "turbo"), "fake-small"))
    c = tracker.connect()
    try:
        defaults.put(c, "launch.model", "fake-big")
        defaults.put(c, "launch.effort", "turbo")
        got = {}
        for on in ("claude", "api"):
            defaults.put(c, "driver.on", on)
            got[on] = _dests(c)["launch"]
    finally:
        c.close()
    assert got == {"claude": "opus", "api": "fake-big · turbo"}


# ── 이슈 #20705 ───────────────────────────────────────────────────────────────

def test_screen_send_is_not_held(monkeypatch):
    import console
    got = []
    monkeypatch.setattr(console.sessionchat, "send", lambda conn, iid, fields, files, **kw: got.append(kw["hold"]) or (200, {}))
    monkeypatch.setattr(console, "_agents_or_none", lambda: ([], ""))
    console.sessionchat_send(1, {"sid": [sd.SID], "text": [f"{screensend.HEAD} 봐 줘\n\n화면: /x"]}, [])
    console.sessionchat_send(1, {"sid": [sd.SID], "text": ["봐 줘"]}, [])
    assert got == [0.0, 5.0]                                                   # 설계 4.1 — 화면 보내기는 뺀다


@pytest.mark.parametrize("text, want", [
    ("「앞 글」 대신 이 글을 따른다.\n\n고친 글", "고친 글"),
    ("「앞 글」 대신 이 글을 따른다.\n\n" + screensend.HEAD + " 고친 글", "고친 글"),
    (screensend.HEAD + " 화면 글", "화면 글"),
    ("「앞 글」 대신 이 글을 따른다.", ""),
    ("그냥 글\n둘째 줄", "그냥 글\n둘째 줄"),
])
def test_one_line_previews_skip_the_swap_line(text, want):
    assert screensend.bare(text) == want
    assert screensend._quote(text) == want.split("\n")[0]
