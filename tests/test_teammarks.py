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
                   "issues": 0, "error": None}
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
    assert inbox.mark_status() == {"group": None, "n": 0, "shot": "crop", "cap": 12}
    _c, a = inbox.handle_mark(_console_mark())
    assert a["group"] != tg and a["n"] == 1
    assert len(tracker.list_ideas(conn, parent_id=tg)) == 1


def test_team_pull_after_console_mark_does_not_join_console_group(conn, tok):
    _c, a = inbox.handle_mark(_console_mark())
    teammarks.pull(fetch=Fake([_mark(1), _mark(2)]), url="http://x", token_file=tok)
    assert len(tracker.list_ideas(conn, parent_id=a["group"])) == 1
    assert inbox.mark_status() == {"group": a["group"], "n": 1, "shot": "crop", "cap": 12}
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


# ── 남의 마크는 찍은 사람마다 받은 요청(이슈 #20442) ───────────────────────────────────────────

import flow  # noqa: E402
import markreq  # noqa: E402
import notify  # noqa: E402
from team_fixture import joined  # noqa: E402

URL = "http://x:1"
T0 = 1_800_000_000.0


@pytest.fixture()
def me(conn):
    """내(bob)가 관제소 담당자인 합류한 콘솔 — 남의 마크가 받은 요청 이슈가 되는 자리."""
    joined(conn, login="bob")
    tracker.setting_set(conn, "team.srv.team.console_keeper", "bob")
    return conn


@pytest.fixture()
def bell(monkeypatch):
    """알림을 모은다 — 발송처는 안 부른다."""
    got = {"detail": [], "emit": []}
    monkeypatch.setattr(notify, "emit_detail",
                        lambda kind, title, **kw: got["detail"].append((kind, title, kw)) or (True, ""))
    monkeypatch.setattr(notify, "emit",
                        lambda kind, title, **kw: got["emit"].append((kind, title, kw)) or True)
    return got


def _portal_issues(conn):
    rows = conn.execute("SELECT * FROM issue WHERE src_kind='web' AND substr(src_detail, 1, ?)=? ORDER BY id",
                        (len(tracker.PORTAL_MARK_HEAD), tracker.PORTAL_MARK_HEAD)).fetchall()
    return [dict(r) for r in rows]


def _pull_as(conn, marks, tok, **kw):
    return teammarks.pull(fetch=Fake(marks), url=URL, token_file=tok, **kw)


def test_marks_of_others_become_one_issue_per_person(me, tok, bell):
    marks = [_mark(1, login="Sonhwangh"), _mark(2, login="carol"), _mark(3, login="sonhwangh"),
             _mark(4, login="carol"), _mark(5, login="BOB")]
    res = _pull_as(me, marks, tok)
    assert (res["added"], res["issues"], res["error"]) == (1, 2, None)
    a, b = _portal_issues(me)
    assert [(r["src_detail"], r["source"], r["tags"]) for r in (a, b)] == [
        (tracker.PORTAL_MARK_HEAD + "Sonhwangh", "team-mark:1", "repo:edge"),
        (tracker.PORTAL_MARK_HEAD + "carol", "team-mark:2", "repo:edge")]
    assert [r["title"] for r in (a, b)] == ["2곳 · 메모 1", "2곳 · 메모 2"]
    got = markreq.parse(a["body"])
    assert [(m["portal"], m["login"]) for m in got] == [(1, "Sonhwangh"), (3, "sonhwangh")]
    assert all(m["path"] == TEAM + PATH and m["pic"] == "" and m["masked"] == 0 for m in got)
    assert markreq.body(markreq.parse(b["body"])) == b["body"]
    assert flow.received(me) == {a["id"]: "Sonhwangh", b["id"]: "carol"}
    inbox_pieces = [r for r in _all_marks(me) if r["src_detail"] == "팀 포털 마킹"]
    assert [r["source"] for r in inbox_pieces] == ["team-mark:5"]      # 내 마크만 인박스 조각이다
    assert _cursor(me) == "5"
    assert [(k, t, kw["body"], kw["lane"], kw["about"]) for k, t, kw in bell["detail"]] == [
        ("team", f"#{a['id']} 이 나에게 왔다(Sonhwangh)", a["title"], "result", ""),
        ("team", f"#{b['id']} 이 나에게 왔다(carol)", b["title"], "result", "")]


def test_unknown_login_keeps_every_mark_in_the_inbox(conn, tok, bell):
    res = _pull_as(conn, [_mark(1), _mark(2)], tok)
    assert (res["added"], res["issues"]) == (2, 0)
    assert _portal_issues(conn) == [] and bell["detail"] == []


def test_a_console_that_is_not_the_keeper_keeps_every_mark_in_the_inbox(me, tok, bell):
    tracker.setting_set(me, "team.srv.team.console_keeper", "carol")      # 담당자는 다른 사람이다
    res = _pull_as(me, [_mark(1, login="Sonhwangh"), _mark(2, login="dave"), _mark(3, login="bob")], tok)
    assert (res["added"], res["issues"], res["error"]) == (3, 0, None)
    assert _portal_issues(me) == [] and bell["detail"] == [] and flow.received(me) == {}
    assert sorted(r["source"] for r in _all_marks(me)) == ["team-mark:1", "team-mark:2", "team-mark:3"]
    assert len(_team_groups(me)) == 1 and _cursor(me) == "3"


def test_a_mark_without_a_login_stays_in_the_inbox(me, tok, bell):
    res = _pull_as(me, [_mark(1, login=""), _mark(2, login="carol")], tok)
    assert (res["added"], res["issues"]) == (1, 1)
    assert [r["source"] for r in _all_marks(me) if r["src_detail"] == "팀 포털 마킹"] == ["team-mark:1"]


def test_next_pull_makes_a_new_issue(me, tok, bell):
    fake = Fake([_mark(1, login="carol")])
    teammarks.pull(fetch=fake, url=URL, token_file=tok)
    fake.marks.append(_mark(2, login="carol"))
    res = teammarks.pull(fetch=fake, url=URL, token_file=tok)
    assert res["issues"] == 1
    a, b = _portal_issues(me)
    assert (a["title"], b["title"]) == ("메모 1", "메모 2")
    assert [m["portal"] for m in markreq.parse(b["body"])] == [2]
    assert len(bell["detail"]) == 2


def test_crash_before_cursor_neither_repeats_nor_loses(me, tok, bell):
    _pull_as(me, [_mark(1, login="carol"), _mark(2, login="carol")], tok)
    tracker.setting_set(me, teammarks.CURSOR_KEY, "0")                 # 이슈는 섰는데 커서를 올리기 전에 죽었다
    res = _pull_as(me, [_mark(1, login="carol"), _mark(2, login="carol"), _mark(3, login="carol")], tok)
    assert (res["issues"], res["dup"]) == (1, 2)
    first, second = _portal_issues(me)
    assert [m["portal"] for m in markreq.parse(first["body"])] == [1, 2]
    assert [m["portal"] for m in markreq.parse(second["body"])] == [3] and second["source"] == "team-mark:3"
    assert _cursor(me) == "3"
    res = _pull_as(me, [_mark(1, login="carol"), _mark(2, login="carol"), _mark(3, login="carol")], tok)
    assert res["issues"] == 0 and len(_portal_issues(me)) == 2


def test_more_marks_than_one_issue_holds_split_and_drop_none(me, tok, bell):
    marks = [_mark(i, login="carol") for i in range(1, 46)]
    res = _pull_as(me, marks, tok)
    assert res["issues"] == 3
    rows = _portal_issues(me)
    sizes = [len(markreq.parse(r["body"])) for r in rows]
    assert sizes == [20, 20, 5]
    assert [m["portal"] for r in rows for m in markreq.parse(r["body"])] == list(range(1, 46))
    assert [r["source"] for r in rows] == ["team-mark:1", "team-mark:21", "team-mark:41"]
    assert _cursor(me) == "45" and len(bell["detail"]) == 3


def test_dirty_fields_are_cleaned_and_an_unreadable_mark_goes_to_the_inbox(me, tok, bell, monkeypatch):
    real = markreq.body

    def body(marks):
        if any("망가진" in m["memo"] for m in marks):
            raise ValueError("읽히지 않는다")
        return real(marks)

    monkeypatch.setattr(markreq, "body", body)
    marks = [_mark(1, login="carol", title="줄\n바꿈", excerpt="발췌\r\n둘째"),
             _mark(2, login="carol", memo="망가진 메모"), _mark(3, login="carol")]
    res = _pull_as(me, marks, tok)
    assert (res["issues"], res["added"], res["error"]) == (1, 1, None)
    (row,) = _portal_issues(me)
    got = markreq.parse(row["body"])
    assert [m["portal"] for m in got] == [1, 3] and "\n" not in got[0]["title"] and "\n" not in got[0]["excerpt"]
    assert [r["source"] for r in _all_marks(me) if r["src_detail"] == "팀 포털 마킹"] == ["team-mark:2"]
    assert _cursor(me) == "3"


def test_a_failed_create_holds_the_cursor_back(me, tok, bell, monkeypatch):
    real = tracker.create

    def create(conn, title, **kw):
        if kw.get("source") == "team-mark:2":
            return None
        return real(conn, title, **kw)

    monkeypatch.setattr(tracker, "create", create)
    marks = [_mark(1, login="carol"), _mark(2, login="dave"), _mark(3, login="erin")]
    res = _pull_as(me, marks, tok)
    assert res["issues"] == 2 and _cursor(me) == "1"                  # 못 만든 2 번 앞까지만 간다
    monkeypatch.setattr(tracker, "create", real)
    res = _pull_as(me, marks, tok)
    assert res["issues"] == 1 and _cursor(me) == "3"                  # 이미 선 1·3 번은 다시 안 서고 2 번만 새로 선다
    assert sorted(r["src_detail"][len(tracker.PORTAL_MARK_HEAD):] for r in _portal_issues(me)) == ["carol", "dave", "erin"]


def test_a_pull_waits_for_the_other_and_never_double_creates(me, tok, bell, monkeypatch):
    monkeypatch.setattr(teammarks, "PULL_WAIT", 0.05)
    marks = [_mark(1, login="carol")]
    assert teammarks._pull_lock.acquire(timeout=1)                    # 저절로 가져오기가 쥐고 있다
    try:
        res = _pull_as(me, marks, tok)
    finally:
        teammarks._pull_lock.release()
    assert res["error"] == "busy" and _portal_issues(me) == [] and _cursor(me) == ""
    assert teammarks.message(error="busy") == teammarks.REASONS["busy"]
    assert _pull_as(me, marks, tok)["issues"] == 1


def test_message_and_query_carry_the_issue_count():
    assert teammarks.message(added=0, issues=2) == "받은 요청 2건을 세웠다"
    assert teammarks.message(added=1, issues=2) == "팀 포털 마크 1건을 담았다 · 받은 요청 2건을 세웠다"
    assert teammarks.message() == "새 마크가 없다"
    q = urllib.parse.parse_qs(teammarks.redirect_query({"added": 1, "issues": 2}))
    assert teammarks.message_from_query(q) == teammarks.message(added=1, issues=2)


# ── 저절로 가져오기(1분 고리) ───────────────────────────────────────────────────────────────


@pytest.fixture()
def keeper(me, tok, monkeypatch):
    """`me` 에 포털 주소와 읽기 토큰이 더해진 콘솔."""
    monkeypatch.setattr(teammarks, "settings", lambda: (URL, tok))
    return me


@pytest.fixture()
def spy(monkeypatch):
    calls = []

    def pull(**kw):
        calls.append(kw)
        return {"added": 0, "dup": 0, "skipped": 0, "handled": 0, "relinked": 0, "pending": 0, "issues": 0,
                "error": None}

    monkeypatch.setattr(teammarks, "pull", pull)
    return calls


def test_auto_tick_follows_the_setting(keeper, spy):
    teammarks.auto_tick(T0)
    assert len(spy) == 1                                              # 처음엔 바로
    teammarks.auto_tick(T0 + 599)
    assert len(spy) == 1                                              # 10분(공장값) 전에는 안 부른다
    teammarks.auto_tick(T0 + 600)
    assert len(spy) == 2
    tracker.setting_set(keeper, "mark.portal", "30")
    teammarks.auto_tick(T0 + 600 + 1799)
    assert len(spy) == 2
    teammarks.auto_tick(T0 + 600 + 1800)
    assert len(spy) == 3
    tracker.setting_set(keeper, "mark.portal", "0")
    teammarks.auto_tick(T0 + 10 ** 6)
    assert len(spy) == 3                                              # 끔


def test_auto_tick_pulls_only_for_the_keeper_with_a_portal_address(keeper, spy, monkeypatch):
    tracker.setting_set(keeper, "team.srv.team.console_keeper", "carol")
    teammarks.auto_tick(T0)
    assert spy == []                                                  # 담당자가 아니다
    tracker.setting_set(keeper, "team.srv.team.console_keeper", "BOB")
    teammarks.auto_tick(T0)
    assert len(spy) == 1                                              # 대소문자 무시
    monkeypatch.setattr(teammarks, "settings", lambda: ("", "/nope"))
    teammarks.auto_tick(T0 + 10 ** 5)
    assert len(spy) == 1                                              # 주소가 없다
    assert teammarks.auto_state(keeper)["why"] == ""


def test_a_console_that_has_not_joined_never_auto_pulls(conn, tok, spy, monkeypatch):
    monkeypatch.setattr(teammarks, "settings", lambda: (URL, tok))
    tracker.setting_set(conn, "team.login", "bob")
    tracker.setting_set(conn, "team.srv.team.console_keeper", "bob")
    teammarks.auto_tick(T0)
    assert spy == []


def test_auto_state_records_the_result(keeper, tok, bell):
    assert teammarks.auto_state(keeper) == {"ok_at": "", "fail_at": "", "why": ""}
    teammarks.auto_tick(T0, fetch=Fake([]))
    st = teammarks.auto_state(keeper)
    assert st["ok_at"] and st["why"] == "" and st["fail_at"] == ""
    teammarks.auto_tick(T0 + 600, fetch=Fake([], status=401))
    st = teammarks.auto_state(keeper)
    assert st["why"] == "401" and st["fail_at"] and st["ok_at"]


def test_failure_after_success_tells_once(keeper, tok, bell):
    teammarks.auto_tick(T0, fetch=Fake([]))
    teammarks.auto_tick(T0 + 600, fetch=Fake([], status=503))
    teammarks.auto_tick(T0 + 1200, fetch=Fake([], status=503))
    assert bell["emit"] == [("team", "팀 포털 마크를 못 가져온다",
                             {"body": teammarks.REASONS["503"], "url": "/settings#sec-g-mark", "prio": 3,
                              "about": "팀 포털 마크",
                              "gist": "마크 가져오기가 되다가 멈췄다 — 설정 화면에서 까닭을 본다"})]
    teammarks.auto_tick(T0 + 1800, fetch=Fake([]))                     # 다시 되면 알림 없이 상태만
    assert len(bell["emit"]) == 1 and teammarks.auto_state(keeper)["why"] == ""
    teammarks.auto_tick(T0 + 2400, fetch=Fake([], status=401))         # 다시 안 되기 시작하면 또 한 번
    assert [e[2]["body"] for e in bell["emit"]] == [teammarks.REASONS["503"], teammarks.REASONS["401"]]


def test_never_worked_tells_nothing(keeper, bell):
    teammarks.auto_tick(T0, fetch=Fake([], status=401))
    teammarks.auto_tick(T0 + 600, fetch=Fake([], status=401))
    assert bell["emit"] == [] and teammarks.auto_state(keeper)["why"] == "401"
    assert teammarks.auto_state(keeper)["ok_at"] == ""


def test_a_missing_token_before_any_success_is_a_state_not_a_notice(keeper, bell, tmp_path, monkeypatch):
    monkeypatch.setattr(teammarks, "settings", lambda: (URL, str(tmp_path / "nope")))
    teammarks.auto_tick(T0, fetch=Fake([]))
    assert bell["emit"] == [] and teammarks.auto_state(keeper)["why"] == "no_token"


def test_a_crash_inside_pull_is_a_failure_not_a_dead_loop(keeper, bell, monkeypatch):
    teammarks.auto_tick(T0, fetch=Fake([]))
    monkeypatch.setattr(teammarks, "pull", lambda **kw: (_ for _ in ()).throw(RuntimeError("db")))
    teammarks.auto_tick(T0 + 600)
    assert teammarks.auto_state(keeper)["why"] == "internal" and len(bell["emit"]) == 1


def test_auto_state_survives_garbage(conn):
    tracker.setting_set(conn, "team_marks.auto", "{{")
    assert teammarks.auto_state(conn) == {"ok_at": "", "fail_at": "", "why": ""}


def test_start_thread_loops_without_dying(monkeypatch):
    calls = []

    def tick(now=None, **kw):
        calls.append(now)
        if len(calls) == 1:
            raise RuntimeError("한 번 실패")
        if len(calls) == 3:
            raise SystemExit

    monkeypatch.setattr(teammarks, "auto_tick", tick)
    with pytest.raises(SystemExit):
        teammarks._loop(wait=lambda s: None)
    assert len(calls) == 3


def _forged(conn, mark_id, created_login, source=""):
    """포털 요청 꼴의 이슈 — 본문과 출처 글(`PORTAL_MARK_HEAD`)은 같고 만든 사람만 다르다. 팀 이슈는 `source` 가 동기화되지 않아 빈다."""
    iid = tracker.create(conn, "흉내", size="S", body=f"### 1\n> 메모\n\n팀 포털 마크: #{mark_id}",
                         source=source, src=("web", tracker.PORTAL_MARK_HEAD + "dave"))
    conn.execute("UPDATE issue SET created_login=? WHERE id=?", (created_login, iid))
    conn.commit()
    return iid


def test_a_teammates_forged_portal_issue_does_not_hide_the_mark(me, tok, bell):
    """포털 요청 꼴의 이슈라도 만든 사람이 내가 아니면(팀원이 만든 팀 이슈) 그 마크를 「이미 실림」으로 치지 않는다."""
    _forged(me, 7, "carol")
    assert 7 not in teammarks._carried(me)
    res = _pull_as(me, [_mark(7, login="dave")], tok)
    assert (res["issues"], res["dup"]) == (1, 0)


def test_my_own_portal_issue_still_carries_its_marks(me):
    _forged(me, 8, "", source="team-mark:8")      # 이 콘솔이 만든 로컬 이슈(만든 사람 칸이 빈다)
    _forged(me, 9, "BOB")                         # 내가 만든 팀 이슈 — 대소문자는 안 가린다
    assert {8, 9} <= teammarks._carried(me)
