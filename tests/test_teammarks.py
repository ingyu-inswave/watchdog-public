"""팀 포털 화면 마크 불러오기(이슈 #2182) — 당기기·중복 방지·묶음·「이슈로만 올리기」.

143 API 는 부르지 않는다 — `pull(fetch=…)` 에 가짜를 넣는다. 트래커는 conftest 의 임시 DB 다.
"""
import json
import os
import sys
import urllib.parse

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import inbox  # noqa: E402
import teammarks  # noqa: E402
import tracker  # noqa: E402

PATH = "/team/ledger/view"
TITLE = "사이트 대장 › 사이트 대장 — EdgeSquare"
TEAM = "https://esqdev.inswave.kr"


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    p = str(tmp_path / "t.db")
    monkeypatch.setattr(tracker, "DB_PATH", p)
    # 기본 길로 143 에 닿는 일이 없게 — 가짜를 안 넣은 호출은 바로 선다.
    monkeypatch.setattr(teammarks, "_http_fetch",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("143 을 불렀다")))
    # 되적기(#2184)도 기본 길로는 143 에 안 닿는다 — 토큰 파일은 없는 자리, 요청 스레드 안에서 돈다.
    monkeypatch.setattr(teammarks, "_http_post",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("143 에 썼다")))
    monkeypatch.setattr(teammarks, "link_token_file", lambda: str(tmp_path / "no-link-token"))
    monkeypatch.setattr(teammarks, "LINK_ASYNC", False)
    c = tracker.connect(p)
    yield c
    c.close()


@pytest.fixture()
def tok(tmp_path):
    p = tmp_path / "ledger-read-token"
    p.write_text("esqlr_secret\n")
    return str(p)


def _mark(i, path=PATH, title=TITLE, **kw):
    m = {"id": i, "createdAt": f"2026-11-27T18:1{i}:34+09:00", "login": f"user{i}",
         "path": path, "title": title, "selector": f"main > div.row:nth-child({i})",
         "excerpt": f"발췌 {i}", "vw": 1280, "vh": 800,
         "rect": {"x": 620, "y": 449, "w": 145, "h": 41}, "memo": f"메모 {i}\n둘째 줄 {i}"}
    m.update(kw)
    return m


class Fake:
    """가짜 143 — `after` 를 지키는(또는 무시하는) 쪽 단위 응답. 부른 주소·헤더를 남긴다."""

    def __init__(self, marks, *, page=200, honor_after=True, team=TEAM, status=200, raw=None):
        self.marks, self.page, self.honor = marks, page, honor_after
        self.team, self.status, self.raw = team, status, raw
        self.calls = []

    def __call__(self, url, headers, timeout):
        self.calls.append((url, headers, timeout))
        if self.status != 200:
            return self.status, b""
        if self.raw is not None:
            return 200, self.raw
        after = int(urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["after"][0])
        rest = [m for m in self.marks if not self.honor or m["id"] > after]
        chunk = rest[:self.page]
        return 200, json.dumps({"marks": chunk, "more": len(rest) > self.page,
                                "teamUrl": self.team}).encode()


def _cursor(conn):
    return tracker.setting_get(conn, teammarks.CURSOR_KEY, "")


def _team_groups(conn):
    return [r for r in tracker.list_ideas(conn) if inbox.is_team_mark_group(r)]


def _all_marks(conn):
    rows = conn.execute("SELECT * FROM issue WHERE source LIKE 'team-mark:%' ORDER BY id").fetchall()
    return [dict(r) for r in rows]


# ── 1. 다섯 마크 한 화면 → 묶음 하나 ─────────────────────────────────────


def test_five_marks_on_one_path_make_one_group(conn, tok):
    fake = Fake([_mark(i) for i in range(1, 6)])
    res = teammarks.pull(fetch=fake, url="http://x:1", token_file=tok)
    assert res == {"added": 5, "dup": 0, "skipped": 0, "handled": 0, "relinked": 0, "pending": 0,
                   "error": None}
    assert fake.calls[0][0] == "http://x:1/ledger/api/team-marks?after=0"
    assert fake.calls[0][1]["authorization"] == "Bearer esqlr_secret"
    assert fake.calls[0][2] == 30
    groups = _team_groups(conn)
    assert len(groups) == 1
    g = groups[0]
    assert g["title"] == f"팀 포털 화면 마킹 5건 · {TITLE}"
    assert g["body"].split("\n")[0] == f"팀 포털 화면: {TEAM}{PATH}"
    assert set(g["tags"].split(",")) == {"팀포털마킹", "repo:edge"}
    kids = tracker.list_ideas(conn, parent_id=g["id"])
    assert len(kids) == 5
    for k in kids:
        i = int(k["source"].split(":")[1])
        assert k["title"] == f"메모 {i}"
        assert k["tags"] == "repo:edge"
        b = k["body"]
        assert b.startswith(f"화면: {TEAM}{PATH} ({TITLE}) · 1280×800")
        assert f"자리: main > div.row:nth-child({i})" in b
        assert f"글: 「발췌 {i}」" in b
        assert "좌표: 620,449 · 145×41" in b
        assert f"찍은 사람: user{i} · 2026-11-27 18:1{i}" in b
        assert f"팀 포털 마크: #{i}" in b
        assert b.endswith(f"둘째 줄 {i}")
    assert _cursor(conn) == "5"


# ── 2. 다시 당겨도 중복이 없다 ─────────────────────────────────────────


def test_second_pull_adds_nothing(conn, tok):
    marks = [_mark(i) for i in range(1, 6)]
    teammarks.pull(fetch=Fake(marks), url="http://x", token_file=tok)
    fake = Fake(marks)
    res = teammarks.pull(fetch=fake, url="http://x", token_file=tok)
    assert res["added"] == 0 and res["error"] is None
    assert fake.calls[0][0].endswith("?after=5")
    assert len(_all_marks(conn)) == 5
    assert teammarks.message(res["added"]) == "새 마크가 없다"


def test_server_ignoring_after_still_makes_no_duplicates(conn, tok):
    marks = [_mark(i) for i in range(1, 6)]
    teammarks.pull(fetch=Fake(marks), url="http://x", token_file=tok)
    res = teammarks.pull(fetch=Fake(marks, honor_after=False), url="http://x", token_file=tok)
    assert res["added"] == 0 and res["dup"] == 5
    assert len(_all_marks(conn)) == 5
    assert len(_team_groups(conn)) == 1


def test_crash_before_cursor_update_makes_no_duplicates(conn, tok):
    """조각을 만든 뒤 커서를 올리기 전에 죽은 것과 같은 상태(커서 0) — 출처 그물 하나가 막는다."""
    marks = [_mark(i) for i in range(1, 6)]
    teammarks.pull(fetch=Fake(marks), url="http://x", token_file=tok)
    tracker.setting_set(conn, teammarks.CURSOR_KEY, "0")
    res = teammarks.pull(fetch=Fake(marks), url="http://x", token_file=tok)
    assert res["added"] == 0 and res["dup"] == 5
    assert len(_all_marks(conn)) == 5
    assert _cursor(conn) == "5"


def test_deleted_mark_is_not_pulled_again(conn, tok):
    """인박스에서 지운 마크(버림)는 커서가 지나 있어 다시 오지 않는다."""
    marks = [_mark(i) for i in range(1, 4)]
    teammarks.pull(fetch=Fake(marks), url="http://x", token_file=tok)
    victim = [r for r in _all_marks(conn) if r["source"] == "team-mark:2"][0]
    assert inbox.handle_delete(victim["id"], {})[0] == 302
    res = teammarks.pull(fetch=Fake(marks), url="http://x", token_file=tok)
    assert res["added"] == 0
    assert "team-mark:2" not in {r["source"] for r in _all_marks(conn)}
    g = _team_groups(conn)[0]
    assert g["title"].startswith("팀 포털 화면 마킹 2건 · ")


def test_cursor_never_moves_back(conn, tok):
    tracker.setting_set(conn, teammarks.CURSOR_KEY, "9")
    res = teammarks.pull(fetch=Fake([_mark(3)], honor_after=False), url="http://x", token_file=tok)
    assert res["added"] == 0
    assert _cursor(conn) == "9"


# ── 3. more 를 따라간다 ──────────────────────────────────────────────


def test_more_pages_are_followed(conn, tok):
    fake = Fake([_mark(i) for i in range(1, 8)], page=3)
    res = teammarks.pull(fetch=fake, url="http://x", token_file=tok)
    assert res["added"] == 7
    assert [c[0].rsplit("=", 1)[1] for c in fake.calls] == ["0", "3", "6"]
    assert _cursor(conn) == "7"


def test_more_without_progress_stops(conn, tok):
    """`more` 가 참인데 빈 쪽이면 같은 요청을 끝없이 부르지 않는다."""
    raw = json.dumps({"marks": [], "more": True, "teamUrl": TEAM}).encode()
    fake = Fake([], raw=raw)
    res = teammarks.pull(fetch=fake, url="http://x", token_file=tok)
    assert res["added"] == 0 and res["error"] is None
    assert len(fake.calls) == 1


# ── 4. 화면이 둘이면 묶음 둘, 승격된 묶음 뒤엔 새 묶음 ───────────────────


def test_two_paths_make_two_groups(conn, tok):
    marks = [_mark(1), _mark(2, path="/team/build", title="빌드"), _mark(3)]
    teammarks.pull(fetch=Fake(marks), url="http://x", token_file=tok)
    gs = {g["body"].split("\n")[0]: g for g in _team_groups(conn)}
    assert set(gs) == {f"팀 포털 화면: {TEAM}{PATH}", f"팀 포털 화면: {TEAM}/team/build"}
    assert gs[f"팀 포털 화면: {TEAM}{PATH}"]["title"].startswith("팀 포털 화면 마킹 2건")
    assert gs[f"팀 포털 화면: {TEAM}/team/build"]["title"] == "팀 포털 화면 마킹 1건 · 빌드"


def test_next_pull_appends_to_open_group(conn, tok):
    teammarks.pull(fetch=Fake([_mark(1)]), url="http://x", token_file=tok)
    teammarks.pull(fetch=Fake([_mark(1), _mark(2)]), url="http://x", token_file=tok)
    gs = _team_groups(conn)
    assert len(gs) == 1 and gs[0]["title"].startswith("팀 포털 화면 마킹 2건")


@pytest.mark.parametrize("how", ["promote", "close"])
def test_launched_or_closed_group_starts_a_new_group(conn, tok, how):
    teammarks.pull(fetch=Fake([_mark(1)]), url="http://x", token_file=tok)
    gid = _team_groups(conn)[0]["id"]
    if how == "promote":
        assert inbox.handle_promote(gid, {})[0] == 302
    else:
        conn.execute("UPDATE issue SET state='done' WHERE id=?", (gid,))
        conn.commit()
    teammarks.pull(fetch=Fake([_mark(1), _mark(2)]), url="http://x", token_file=tok)
    gs = [g for g in _team_groups(conn) if g["state"] != "done"]
    assert len(gs) == 1 and gs[0]["id"] != gid
    assert gs[0]["title"].startswith("팀 포털 화면 마킹 1건")


def test_null_team_url_keeps_bare_path_and_says_so(conn, tok):
    teammarks.pull(fetch=Fake([_mark(1)], team=None), url="http://x", token_file=tok)
    k = _all_marks(conn)[0]
    assert k["body"].startswith(f"화면: {PATH} (")
    assert "(팀 포털 주소를 받지 못해 경로만 적었다)" in k["body"]


def test_whole_screen_and_invalid_marks(conn, tok):
    marks = [_mark(1, selector="", vw=None, vh=None, rect=None, excerpt="버릴 글"),
             _mark(2, memo="  "),                     # 메모 없음 — 건너뜀
             {"id": "3", "memo": "x", "path": PATH},  # 번호가 정수가 아님 — 건너뜀, 커서도 못 민다
             _mark(4, path="//evil/x"),               # 화면 경로가 아님 — 건너뜀
             _mark(5, rect={"x": 1, "y": 2, "w": 3})]  # 좌표 반쪽 — 좌표만 버림
    res = teammarks.pull(fetch=Fake(marks, honor_after=False), url="http://x", token_file=tok)
    assert res["added"] == 2 and res["skipped"] == 3
    by = {r["source"]: r for r in _all_marks(conn)}
    whole = by["team-mark:1"]["body"]
    assert "자리: (화면 전체)" in whole and "버릴 글" not in whole and "좌표" not in whole
    assert "×" not in whole.split("\n")[0]
    assert "좌표" not in by["team-mark:5"]["body"]
    assert _cursor(conn) == "5"
    assert teammarks.message(2, 3) == "팀 포털 마크 2건을 담았다 · 꼴이 어긋난 3건은 건너뛰었다"


def test_shell_chars_in_path_are_percent_encoded_and_bad_team_url_dropped(conn, tok):
    teammarks.pull(fetch=Fake([_mark(1, path="/team/x?q=$(id)`")], team='https://a"b'),
                   url="http://x", token_file=tok)
    head = _all_marks(conn)[0]["body"].split("\n")[0]
    assert head.startswith("화면: /team/x?q=%24(id)%60 ")


# ── 5. 관제소 마크와 팀 마크는 섞이지 않는다 ─────────────────────────────


def _console_mark(memo="관제소 메모"):
    return json.dumps({"path": "/issues", "title": "이슈", "selector": "main", "excerpt": "e",
                       "vw": 1000, "vh": 700, "rect": {"x": 1, "y": 2, "w": 3, "h": 4}, "memo": memo})


def test_console_mark_after_team_pull_opens_its_own_group(conn, tok):
    teammarks.pull(fetch=Fake([_mark(1)]), url="http://x", token_file=tok)
    tg = _team_groups(conn)[0]["id"]
    assert inbox.mark_status() == {"group": None, "n": 0}
    _c, a = inbox.handle_mark(_console_mark())
    assert a["group"] != tg and a["n"] == 1
    assert len(tracker.list_ideas(conn, parent_id=tg)) == 1


def test_team_pull_after_console_mark_does_not_join_console_group(conn, tok):
    _c, a = inbox.handle_mark(_console_mark())
    teammarks.pull(fetch=Fake([_mark(1), _mark(2)]), url="http://x", token_file=tok)
    assert len(tracker.list_ideas(conn, parent_id=a["group"])) == 1
    assert inbox.mark_status() == {"group": a["group"], "n": 1}
    tg = _team_groups(conn)
    assert len(tg) == 1 and tg[0]["id"] != a["group"]
    assert not inbox.is_mark_group(tg[0])
    assert inbox.open_mark_group(conn)["id"] == a["group"]


# ── 6. 실패는 사유 한 줄, 아무것도 안 바뀐다 ────────────────────────────


def _neterr(*a, **k):
    raise OSError("connection refused")


@pytest.mark.parametrize("case,want", [
    ("missing", "no_token"), ("prefix", "bad_token"), ("401", "401"), ("503", "503"),
    ("500", "http"), ("net", "net"), ("json", "json"), ("shape", "json")])
def test_errors_leave_nothing(conn, tmp_path, tok, case, want):
    tracker.setting_set(conn, teammarks.CURSOR_KEY, "2")
    token_file = tok
    fetch = Fake([_mark(3)])
    if case == "missing":
        token_file = str(tmp_path / "nope")
    elif case == "prefix":
        token_file = str(tmp_path / "bad")
        open(token_file, "w").write("ghp_xxx\n")
    elif case in ("401", "503", "500"):
        fetch = Fake([], status=int(case))
    elif case == "net":
        fetch = _neterr
    elif case == "json":
        fetch = Fake([], raw=b"<html>")
    elif case == "shape":
        fetch = Fake([], raw=b'{"marks": 3}')
    res = teammarks.pull(fetch=fetch, url="http://x", token_file=token_file)
    assert res["error"] == want and res["added"] == 0
    assert _all_marks(conn) == [] and tracker.list_ideas(conn) == []
    assert _cursor(conn) == "2"
    assert teammarks.message(error=want) == teammarks.REASONS[want]
    assert teammarks.redirect_query(res) == f"tme={want}"


def test_no_url_stops_before_reading_token(conn, monkeypatch):
    monkeypatch.setattr(teammarks, "settings", lambda: ("", "/nope"))
    res = teammarks.pull(fetch=Fake([_mark(1)]))
    assert res["error"] == "no_url" and _all_marks(conn) == []


def test_settings_default_and_site(monkeypatch, tmp_path):
    import sitecfg
    url, tf = teammarks.settings()
    assert url == ""            # 핵심엔 사설 주소를 적지 않는다 — 개인 site.toml 이 준다
    assert tf == os.path.expanduser("~/.config/esq/ledger-read-token")
    site = tmp_path / "site.toml"
    site.write_text('[team_portal]\nurl = "http://h:9/"\ntoken_file = "/t/f"\n')
    monkeypatch.setenv("WATCHDOG_SITE", str(site))
    sitecfg.reset_for_tests()
    assert teammarks.settings() == ("http://h:9", "/t/f")


# ── 7. 이슈로만 올리기 ───────────────────────────────────────────────


def test_promote_only_team_group(conn, tok, monkeypatch):
    import issues
    monkeypatch.setattr(issues, "handle_session_launch",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("세션을 띄웠다")))
    teammarks.pull(fetch=Fake([_mark(1), _mark(2)]), url="http://x", token_file=tok)
    g = _team_groups(conn)[0]
    code, _html, loc = inbox.handle_promote(g["id"], {"token": ["T"]})
    assert (code, loc) == (302, f"/issues/{g['id']}")
    row = tracker.get(conn, g["id"])
    assert row["kind"] == "normal" and row["size"] == "M"
    assert "repo:edge" in row["tags"].split(",") and "팀포털마킹" in row["tags"].split(",")
    assert "메모 1" in row["body"] and "팀 포털 마크: #2" in row["body"]
    assert row["body"].startswith(f"팀 포털 화면: {TEAM}{PATH}")
    for k in _all_marks(conn):
        assert (k["kind"], k["state"], k["parent_id"]) == ("idea", "done", g["id"])
    logs = [r["text"] for r in tracker.logs(conn, g["id"])]
    assert any("[인박스 정리] 마크 2개를 이슈 본문으로 옮기고 닫았다 — 세션은 띄우지 않았다" in t
               for t in logs), logs
    assert inbox.mark_preamble(row).startswith("[팀 포털 마킹]")
    assert "tools/build-service/" in inbox.mark_preamble(row)


def test_promote_only_plain_idea_detaches_children(conn):
    inbox.handle_new({"text": ["부모"]})
    inbox.handle_new({"text": ["자식"]})
    rows = {r["title"]: r["id"] for r in tracker.list_ideas(conn)}
    inbox.handle_group(rows["부모"], {"child": [str(rows["자식"])]})
    code, _h, loc = inbox.handle_promote(rows["부모"], {})
    assert (code, loc) == (302, f"/issues/{rows['부모']}")
    assert tracker.get(conn, rows["부모"])["kind"] == "normal"
    kid = tracker.get(conn, rows["자식"])
    assert (kid["kind"], kid["parent_id"], kid["state"]) == ("idea", None, "open")
    logs = [r["text"] for r in tracker.logs(conn, rows["부모"])]
    assert any("묶여 있던 조각 1개를 인박스로 돌려보냈다 — 세션은 띄우지 않았다" in t for t in logs)


def test_promote_single_mark_makes_one_issue_and_recounts_group(conn, tok):
    teammarks.pull(fetch=Fake([_mark(1), _mark(2), _mark(3)]), url="http://x", token_file=tok)
    g = _team_groups(conn)[0]
    one = [r for r in _all_marks(conn) if r["source"] == "team-mark:2"][0]
    assert inbox.handle_promote(one["id"], {})[0] == 302
    r = tracker.get(conn, one["id"])
    assert (r["kind"], r["parent_id"]) == ("normal", None)
    assert tracker.get(conn, g["id"])["title"] == f"팀 포털 화면 마킹 2건 · {TITLE}"
    # 같은 마크를 두 번 올릴 수 없다 — 이미 이슈다.
    assert inbox.handle_promote(one["id"], {})[0] == 400


def test_promote_rejects_issue(conn):
    iid = tracker.create(conn, "진짜 이슈", size="M")
    assert inbox.handle_promote(iid, {})[0] == 400


def test_launch_of_team_group_closes_marks_with_team_preamble(conn, tok, monkeypatch):
    """발사 길도 팀 묶음을 마킹 묶음으로 다룬다 — 같은 정리 함수다."""
    import issues
    monkeypatch.setattr(issues, "handle_session_launch",
                        lambda iid, form, **kw: (302, "", f"/issues/{iid}"))
    teammarks.pull(fetch=Fake([_mark(1)]), url="http://x", token_file=tok)
    gid = _team_groups(conn)[0]["id"]
    code, _h, loc = inbox.handle_launch(gid, {})
    assert loc == f"/issues/{gid}"
    assert all(k["state"] == "done" for k in _all_marks(conn))
    logs = [r["text"] for r in tracker.logs(conn, gid)]
    assert any("마크 1개를 이슈 본문으로 옮기고 닫았다 — 내용은 이미 발사 프롬프트에 실렸다" in t
               for t in logs)


def test_detail_has_promote_button_and_mark_rows(conn, tok):
    teammarks.pull(fetch=Fake([_mark(1, excerpt="<b>x</b>")]), url="http://x", token_file=tok)
    gid = _team_groups(conn)[0]["id"]
    html = inbox.render_detail("tok", gid)
    assert f"/inbox/{gid}/promote" in html and "이슈로만 올리기" in html
    assert 'class="row-detail markrow"' in html
    assert "<b>x</b>" not in html and "&lt;b&gt;x" in html


# ── 8. 화면과 라우트 ─────────────────────────────────────────────────


def test_inbox_page_shows_button_and_messages(conn):
    html = inbox.render_page("tok")
    assert "/inbox/team-marks" in html and "팀 포털 마크 불러오기" in html
    html = inbox.render_page("tok", team="팀 포털 마크 3건을 담았다")
    assert 'class="toast"' in html and "팀 포털 마크 3건을 담았다" in html


def test_routes(conn, tok, monkeypatch):
    import urllib.error
    import urllib.request
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    fake = Fake([_mark(1), _mark(2)])
    monkeypatch.setattr(teammarks, "_http_fetch", fake)
    monkeypatch.setattr(teammarks, "settings", lambda: ("http://fake", tok))

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    op = urllib.request.build_opener(NoRedirect)

    def post(path, token):
        data = urllib.parse.urlencode({"token": token}).encode()
        try:
            r = op.open(c.base + path, data=data)
            return r.status, r.headers.get("Location"), r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Location"), e.read().decode()

    with LiveConsole() as c:
        for bad in ("", "bad"):
            assert post("/inbox/team-marks", bad)[0] == 403
        assert fake.calls == [] and tracker.list_ideas(conn) == []
        code, loc, _b = post("/inbox/team-marks", "tok")
        assert (code, loc) == (302, "/inbox?tm=2")
        assert len(fake.calls) == 1
        st, page = c.get("/inbox?tm=2")
        assert st == 200 and "팀 포털 마크 2건을 담았다" in page and "팀 포털 마크 불러오기" in page
        st, page = c.get("/inbox?tme=401")
        assert teammarks.REASONS["401"] in page
        st, page = c.get("/inbox?tme=%3Cscript%3E")
        assert 'class="toast"' not in page      # 표 밖 사유 키는 글을 안 짓는다
        gid = _team_groups(conn)[0]["id"]
        assert post(f"/inbox/{gid}/promote", "bad")[0] == 403
        assert tracker.get(conn, gid)["kind"] == "idea"
        code, loc, _b = post(f"/inbox/{gid}/promote", "tok")
        assert (code, loc) == (302, f"/issues/{gid}")
        assert tracker.get(conn, gid)["kind"] == "normal"
        assert c.get("/inbox/team-marks")[0] == 404


# ── 리뷰 수리 1회차 ───────────────────────────────────────────────────

REAL_FETCH = teammarks._http_fetch      # 모듈을 실을 때 잡아 둔다 — 픽스처가 갈아 끼우기 전 진짜 함수


def _no_launch(monkeypatch):
    import issues
    monkeypatch.setattr(issues, "handle_session_launch",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("세션을 띄웠다")))


def test_closed_team_mark_cannot_become_a_second_issue(conn, tok, monkeypatch):
    """묶음을 올리면 마크는 닫힌다(state='done', kind='idea'). 그 마크를 다시 올리거나 띄우면 같은 마크가 이슈
    둘이 된다 — 둘 다 400 이고 아무것도 안 바뀐다."""
    _no_launch(monkeypatch)
    teammarks.pull(fetch=Fake([_mark(1), _mark(2)]), url="http://x", token_file=tok)
    gid = _team_groups(conn)[0]["id"]
    assert inbox.handle_promote(gid, {})[0] == 302
    for k in _all_marks(conn):
        code, html, loc = inbox.handle_promote(k["id"], {})
        assert (code, loc) == (400, "") and inbox.CLOSED_IDEA in html
        code, html, loc = inbox.handle_launch(k["id"], {"token": ["T"], "pf_force": ["1"]})
        assert (code, loc) == (400, "") and inbox.CLOSED_IDEA in html
        r = tracker.get(conn, k["id"])
        assert (r["kind"], r["state"], r["parent_id"]) == ("idea", "done", gid)
    assert conn.execute("SELECT COUNT(*) FROM issue WHERE kind<>'idea'").fetchone()[0] == 1


def test_closed_console_mark_is_guarded_too(conn, monkeypatch):
    import issues
    monkeypatch.setattr(issues, "handle_session_launch",
                        lambda iid, form, **kw: (302, "", f"/issues/{iid}"))
    _c, a = inbox.handle_mark(_console_mark())
    assert inbox.handle_launch(a["group"], {})[2] == f"/issues/{a['group']}"
    assert tracker.get(conn, a["id"])["state"] == "done"
    _no_launch(monkeypatch)
    assert inbox.handle_launch(a["id"], {})[0] == 400
    assert inbox.handle_promote(a["id"], {})[0] == 400
    assert tracker.get(conn, a["id"])["kind"] == "idea"


def test_closed_idea_detail_hides_launch_and_promote(conn, tok):
    teammarks.pull(fetch=Fake([_mark(1)]), url="http://x", token_file=tok)
    gid = _team_groups(conn)[0]["id"]
    kid = _all_marks(conn)[0]["id"]
    open_html = inbox.render_detail("tok", kid)
    assert f"/inbox/{kid}/launch" in open_html and f"/inbox/{kid}/promote" in open_html
    inbox.handle_promote(gid, {})
    html = inbox.render_detail("tok", kid)
    assert f"/inbox/{kid}/launch" not in html and f"/inbox/{kid}/promote" not in html
    assert inbox.CLOSED_IDEA in html


def test_cursor_does_not_move_back_under_overlapping_pulls(conn, tok):
    """두 당기기가 겹친 꼴 — 이 당기기가 커서 0 을 읽고 도는 사이 다른 당기기가 10 까지 올렸다."""
    inner = Fake([_mark(1), _mark(2)])

    def racing(url, headers, timeout):
        c = tracker.connect()
        try:
            tracker.setting_set(c, teammarks.CURSOR_KEY, "10")
        finally:
            c.close()
        return inner(url, headers, timeout)

    res = teammarks.pull(fetch=racing, url="http://x", token_file=tok)
    assert res["added"] == 2
    assert _cursor(conn) == "10"


def _incomplete():
    import http.client
    return http.client.IncompleteRead(b"par")


@pytest.mark.parametrize("exc", [_incomplete, lambda: ValueError("unknown url type"),
                                 lambda: TimeoutError("timed out")])
def test_fetch_never_raises(conn, tok, exc):
    def boom(*a, **k):
        raise exc()
    res = teammarks.pull(fetch=boom, url="http://x", token_file=tok)
    assert res["error"] == "net" and _all_marks(conn) == []


def test_real_fetch_with_bad_url_is_a_reason_not_an_exception():
    """진짜 `_http_fetch` 에 scheme 없는 주소 — 네트워크에 닿기 전에 ValueError 가 나는 자리다."""
    assert teammarks.fetch_all("no-scheme-host", "esqlr_x", 0, fetch=REAL_FETCH) == ([], None, "net")
