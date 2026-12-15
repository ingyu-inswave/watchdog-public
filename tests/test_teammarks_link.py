"""팀 포털 마크 되적기(이슈 #2184) — 승격 뒤 이슈 번호 적기·미루기·다시 적기, 처리된 마크 안 담기.

143 은 부르지 않는다 — `_http_post` 자리에 가짜를 넣는다. 트래커는 임시 DB 다.
계약은 EdgeSquare `tools/build-service/README.md` 「마크 되적기 API」 — 응답 `{ok: true, mark: {…, issue}}`.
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

from test_teammarks import Fake, _all_marks, _mark, _team_groups  # noqa: E402

URL = "http://x:1"
_LINK_TOKEN_FILE = teammarks.link_token_file      # 픽스처가 갈아 끼우기 전의 원래 함수


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    p = str(tmp_path / "t.db")
    monkeypatch.setattr(tracker, "DB_PATH", p)
    monkeypatch.setattr(teammarks, "_http_fetch",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("143 을 불렀다")))
    monkeypatch.setattr(teammarks, "_http_post",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("143 에 썼다")))
    monkeypatch.setattr(teammarks, "LINK_ASYNC", False)
    read = tmp_path / "ledger-read-token"
    read.write_text("esqlr_secret\n")
    monkeypatch.setattr(teammarks, "settings", lambda: (URL, str(read)))
    monkeypatch.setattr(teammarks, "link_token_file", lambda: str(tmp_path / "link-token"))
    c = tracker.connect(p)
    yield c
    c.close()


@pytest.fixture()
def tok(tmp_path):
    return str(tmp_path / "ledger-read-token")


@pytest.fixture()
def wtok(tmp_path):
    p = tmp_path / "link-token"
    p.write_text("esqlw_write\n")
    return str(p)


class Post:
    """가짜 되적기 — 마크 번호마다 정한 답(상태 코드 또는 예외)을 돌려주고 부른 것을 남긴다."""

    def __init__(self, answers=None, default=200, echo=True):
        self.answers, self.default, self.echo = answers or {}, default, echo
        self.calls = []

    def __call__(self, url, headers, body, timeout):
        mid = int(urllib.parse.urlparse(url).path.rsplit("/", 1)[1])
        sent = json.loads(body)
        self.calls.append((url, headers, sent, timeout))
        a = self.answers.get(mid, self.default)
        if isinstance(a, Exception):
            raise a
        if a != 200:
            return a, b""
        issue = sent.get("issue", 1) if self.echo else 999999
        return 200, json.dumps({"ok": True, "mark": {"id": mid, "state": sent.get("state", "open"), "issue": issue}}).encode()


def _pending(conn):
    return json.loads(tracker.setting_get(conn, teammarks.PENDING_KEY, "") or "{}")


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def _pull(conn, marks, tok):
    return teammarks.pull(fetch=Fake(marks), url=URL, token_file=tok)


# ── 1. 이슈에 실린 마크 번호 찾기 ──────────────────────────────────────


def test_marks_of_issue_reads_source_and_indented_body_lines():
    row = {"source": "team-mark:7",
           "body": "팀 포털 화면: x\n\n- 메모\n  팀 포털 마크: #3\n    팀 포털 마크: #12 \n"
                   "본문 중 팀 포털 마크: #99 는 줄 머리가 아니다\n팀 포털 마크: #0"}
    assert teammarks.marks_of_issue(row) == [3, 7, 12]
    assert teammarks.marks_of_issue({"source": "mark:1", "body": ""}) == []
    assert teammarks.marks_of_issue(None) == []


# ── 2. 승격하면 이슈 번호를 적는다 ─────────────────────────────────────


def test_promote_group_writes_issue_number_to_each_mark(conn, tok, wtok, monkeypatch):
    post = Post()
    monkeypatch.setattr(teammarks, "_http_post", post)
    _pull(conn, [_mark(1), _mark(2)], tok)
    gid = _team_groups(conn)[0]["id"]
    assert inbox.handle_promote(gid, {})[:3:2] == (302, f"/issues/{gid}")
    assert [c[0] for c in post.calls] == [f"{URL}/ledger/api/team-marks/1", f"{URL}/ledger/api/team-marks/2"]
    for _url, headers, sent, timeout in post.calls:
        assert headers["authorization"] == "Bearer esqlw_write"
        assert headers["content-type"] == "application/json"
        assert sent == {"issue": gid}          # 준 칸만 — 상태·처리 메모는 덮지 않는다
        assert timeout == teammarks.LINK_TIMEOUT
    assert any(t == "[팀 포털] 마크 #1·#2 에 이 이슈 번호를 적었다" for t in _logs(conn, gid))
    assert _pending(conn) == {}


def test_promote_single_mark_writes_only_that_mark(conn, tok, wtok, monkeypatch):
    post = Post()
    monkeypatch.setattr(teammarks, "_http_post", post)
    _pull(conn, [_mark(1), _mark(2), _mark(3)], tok)
    one = [r for r in _all_marks(conn) if r["source"] == "team-mark:2"][0]
    assert inbox.handle_promote(one["id"], {})[0] == 302
    assert [(c[0].rsplit("/", 1)[1], c[2]) for c in post.calls] == [("2", {"issue": one["id"]})]


def test_launch_writes_issue_number_too(conn, tok, wtok, monkeypatch):
    import issues
    post = Post()
    monkeypatch.setattr(teammarks, "_http_post", post)
    monkeypatch.setattr(issues, "handle_session_launch",
                        lambda iid, form, **kw: (200, "", f"/issues/{iid}"))
    _pull(conn, [_mark(4)], tok)
    gid = _team_groups(conn)[0]["id"]
    assert inbox.handle_launch(gid, {})[2] == f"/issues/{gid}"
    assert [c[2] for c in post.calls] == [{"issue": gid}]


def test_failed_launch_writes_nothing(conn, tok, wtok, monkeypatch):
    import issues
    monkeypatch.setattr(issues, "handle_session_launch", lambda iid, form, **kw: (502, "실패", ""))
    _pull(conn, [_mark(4)], tok)
    gid = _team_groups(conn)[0]["id"]
    inbox.handle_launch(gid, {})               # _http_post 가 불리면 AssertionError — 승격도 안 됐다
    assert tracker.get(conn, gid)["kind"] == "idea"


def test_plain_idea_promotion_never_touches_team_portal(conn, wtok, monkeypatch):
    monkeypatch.setattr(teammarks.threading, "Thread",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("스레드를 띄웠다")))
    monkeypatch.setattr(teammarks, "LINK_ASYNC", True)
    inbox.handle_new({"text": ["그냥 조각"]})
    iid = tracker.list_ideas(conn)[0]["id"]
    assert inbox.handle_promote(iid, {})[0] == 302
    assert _pending(conn) == {}


def test_async_link_runs_off_the_request_thread(conn, tok, wtok, monkeypatch):
    started = []

    class T:
        def __init__(self, target, args, name, daemon):
            started.append((target, args, name, daemon))

        def start(self):
            pass

    monkeypatch.setattr(teammarks.threading, "Thread", T)
    monkeypatch.setattr(teammarks, "LINK_ASYNC", True)
    _pull(conn, [_mark(1)], tok)
    gid = _team_groups(conn)[0]["id"]
    assert inbox.handle_promote(gid, {})[0] == 302
    assert started == [(teammarks.link_issue, (gid,), f"team-mark-link-{gid}", True)]


# ── 3. 실패는 승격을 되돌리지 않고 미룬다 ─────────────────────────────


def test_unreachable_portal_defers_all_and_stops_after_first_try(conn, tok, wtok, monkeypatch):
    post = Post(default=OSError("timed out"))
    monkeypatch.setattr(teammarks, "_http_post", post)
    _pull(conn, [_mark(1), _mark(2), _mark(3)], tok)
    gid = _team_groups(conn)[0]["id"]
    assert inbox.handle_promote(gid, {})[0] == 302
    assert tracker.get(conn, gid)["kind"] == "normal"       # 승격은 그대로다
    assert len(post.calls) == 1                              # 닿지 못하면 남은 건은 부르지 않는다
    assert _pending(conn) == {"1": gid, "2": gid, "3": gid}
    msg = [t for t in _logs(conn, gid) if t.startswith("[팀 포털]")]
    assert msg == ["[팀 포털] 마크 #1·#2·#3 에 이슈 번호를 못 적었다 — 팀 포털에 닿지 못했다. "
                   "다음 「팀 포털 마크 불러오기」 때 다시 적는다"]


def test_missing_token_defers_without_calling(conn, tok):
    _pull(conn, [_mark(1)], tok)
    gid = _team_groups(conn)[0]["id"]
    assert inbox.handle_promote(gid, {})[0] == 302         # _http_post 가 불리면 AssertionError
    assert _pending(conn) == {"1": gid}
    assert any("되적기 토큰 파일이 없다" in t for t in _logs(conn, gid))


def test_read_token_is_not_a_link_token(conn, tok, tmp_path):
    (tmp_path / "link-token").write_text("esqlr_secret\n")
    _pull(conn, [_mark(1)], tok)
    gid = _team_groups(conn)[0]["id"]
    inbox.handle_promote(gid, {})
    assert any("되적기 토큰 꼴이 아니다" in t for t in _logs(conn, gid))


@pytest.mark.parametrize("status, want", [(404, "그 마크가 없다"), (400, "값을 거절했다")])
def test_final_failures_are_not_deferred(conn, tok, wtok, monkeypatch, status, want):
    post = Post(answers={1: status})
    monkeypatch.setattr(teammarks, "_http_post", post)
    _pull(conn, [_mark(1), _mark(2)], tok)
    gid = _team_groups(conn)[0]["id"]
    inbox.handle_promote(gid, {})
    assert len(post.calls) == 2                              # 그 마크만의 답이라 다음 마크는 부른다
    assert _pending(conn) == {}
    logs = _logs(conn, gid)
    assert "[팀 포털] 마크 #2 에 이 이슈 번호를 적었다" in logs
    assert any(t.startswith("[팀 포털] 마크 #1 에 이슈 번호를 못 적었다") and want in t
               and "다시 적지 않는다" in t for t in logs), logs


@pytest.mark.parametrize("status", [401, 503, 500])
def test_key_or_db_failures_defer_the_rest(conn, tok, wtok, monkeypatch, status):
    post = Post(answers={1: status})
    monkeypatch.setattr(teammarks, "_http_post", post)
    _pull(conn, [_mark(1), _mark(2)], tok)
    gid = _team_groups(conn)[0]["id"]
    inbox.handle_promote(gid, {})
    assert len(post.calls) == 1
    assert _pending(conn) == {"1": gid, "2": gid}


def test_answer_without_our_issue_number_is_not_success(conn, tok, wtok, monkeypatch):
    monkeypatch.setattr(teammarks, "_http_post", Post(echo=False))
    _pull(conn, [_mark(1)], tok)
    gid = _team_groups(conn)[0]["id"]
    inbox.handle_promote(gid, {})
    assert _pending(conn) == {"1": gid}


# ── 4. 다음 불러오기가 미룬 것을 먼저 적는다 ───────────────────────────


def test_next_pull_retries_deferred_links(conn, tok, wtok, monkeypatch):
    monkeypatch.setattr(teammarks, "_http_post", Post(default=OSError("down")))
    _pull(conn, [_mark(1), _mark(2)], tok)
    gid = _team_groups(conn)[0]["id"]
    inbox.handle_promote(gid, {})
    assert _pending(conn) == {"1": gid, "2": gid}

    # 아직 안 된다 — 다시 미루고 로그는 또 쌓지 않는다.
    before = len(_logs(conn, gid))
    res = _pull(conn, [_mark(1), _mark(2)], tok)
    assert (res["relinked"], res["pending"]) == (0, 2)
    assert len(_logs(conn, gid)) == before

    post = Post()
    monkeypatch.setattr(teammarks, "_http_post", post)
    res = _pull(conn, [_mark(1), _mark(2), _mark(3)], tok)
    assert (res["relinked"], res["pending"], res["added"]) == (2, 0, 1)
    assert [c[2] for c in post.calls] == [{"issue": gid}, {"issue": gid}]
    assert _pending(conn) == {}
    assert "[팀 포털] 미뤄 둔 마크 #1·#2 에 이 이슈 번호를 적었다" in _logs(conn, gid)
    q = urllib.parse.parse_qs(teammarks.redirect_query(res))
    assert teammarks.message_from_query(q) == \
        "팀 포털 마크 1건을 담았다 · 미뤄 둔 이슈 번호 2건을 팀 포털에 적었다"


def test_retry_drops_final_failures_with_a_log(conn, tok, wtok, monkeypatch):
    monkeypatch.setattr(teammarks, "_http_post", Post(default=OSError("down")))
    _pull(conn, [_mark(1)], tok)
    gid = _team_groups(conn)[0]["id"]
    inbox.handle_promote(gid, {})
    monkeypatch.setattr(teammarks, "_http_post", Post(answers={1: 404}))
    assert teammarks.retry_pending() == 0
    assert _pending(conn) == {}
    assert any("#1 에 이슈 번호를 못 적었다 — 팀 포털에 그 마크가 없다" in t for t in _logs(conn, gid))


def test_bad_pending_value_is_ignored(conn):
    tracker.setting_set(conn, teammarks.PENDING_KEY, "{깨짐")
    assert teammarks.retry_pending() == 0 and teammarks.pending_count() == 0
    tracker.setting_set(conn, teammarks.PENDING_KEY, json.dumps({"x": 1, "2": "a", "3": 0}))
    assert teammarks.pending_count() == 0


# ── 5. 팀 포털에서 이미 처리된 마크는 담지 않는다 ─────────────────────


def test_pull_skips_marks_already_handled_in_team_portal(conn, tok):
    marks = [_mark(1, state="open", issue=None), _mark(2, state="done", issue=None),
             _mark(3, state="dropped", issue=None), _mark(4, state="open", issue=2183),
             _mark(5)]                          # 5 는 상태 칸이 없는 옛 서비스의 마크 — 열린 것으로 본다
    res = _pull(conn, marks, tok)
    assert (res["added"], res["handled"]) == (2, 3)
    assert sorted(r["source"] for r in _all_marks(conn)) == ["team-mark:1", "team-mark:5"]
    assert tracker.setting_get(conn, teammarks.CURSOR_KEY, "") == "5"   # 처리된 번호도 커서가 지난다
    q = urllib.parse.parse_qs(teammarks.redirect_query(res))
    assert teammarks.message_from_query(q) == \
        "팀 포털 마크 2건을 담았다 · 팀 포털에서 이미 처리한 3건은 담지 않았다"


def test_message_from_query_accepts_numbers_and_known_reasons_only():
    assert teammarks.message_from_query({}) is None
    assert teammarks.message_from_query({"tm": ["<b>"]}) is None
    assert teammarks.message_from_query({"tme": ["net"]}) == teammarks.REASONS["net"]
    assert teammarks.message_from_query({"tme": ["모름"], "tm": ["0"]}) == "새 마크가 없다"
    assert teammarks.message_from_query({"tm": ["0"], "tmp": ["2"], "tmh": ["x"]}) == \
        "새 마크가 없다 · 팀 포털에 못 적은 이슈 번호 2건이 남았다(이슈 로그에 사유)"


def test_link_settings_default_and_site(monkeypatch, tmp_path):
    import sitecfg
    assert _LINK_TOKEN_FILE() == os.path.expanduser("~/.config/esq/ledger-mark-link-token")
    site = tmp_path / "site.toml"
    site.write_text('[team_portal]\nurl = "http://h:9"\nlink_token_file = "/t/w"\n')
    monkeypatch.setenv("WATCHDOG_SITE", str(site))
    sitecfg.reset_for_tests()
    assert _LINK_TOKEN_FILE() == "/t/w"


# ── 4. 닫힘 지켜보기 — 이슈를 닫으면 포털에서 「처리함」(이슈 #20442) ─────────────────────────────

T0 = 1_800_000_000.0
WATCH = "team_marks.watch"


def _watch(conn):
    return json.loads(tracker.setting_get(conn, WATCH, "") or "{}")


def _issue_with_marks(conn, *ids, state="open", source=None):
    body = "\n\n".join(f"### {k}\n> 메모\n\n팀 포털 마크: #{m}" for k, m in enumerate(ids, 1))
    iid = tracker.create(conn, "요청", size="S", body=body, source=f"team-mark:{ids[0]}" if source is None else source,
                         src=("web", tracker.PORTAL_MARK_HEAD + "carol"))
    if state != "open":
        tracker.update(conn, iid, state=state)
    return iid


def _linked(conn, post, *ids, **kw):
    """이슈를 세우고 되적기까지 마친 뒤(=지켜보기에 든다) 이슈 번호를 돌려준다."""
    iid = _issue_with_marks(conn, *ids, **kw)
    teammarks.link_issue(iid, post=post, url=URL)
    return iid


def _dones(post):
    return [(int(c[0].rsplit("/", 1)[1]), c[2]) for c in post.calls if "state" in c[2]]


@pytest.fixture()
def seen(monkeypatch):
    """읽기 API 가짜 — 마크 번호별 포털 상태. 부른 횟수를 센다."""
    class Seen(Fake):
        pass

    def make(states):
        fake = Seen([_mark(i, state=st) for i, st in states.items()])
        monkeypatch.setattr(teammarks, "_http_fetch", fake)
        return fake

    return make


def test_link_issue_puts_the_issue_on_the_watch_list(conn, wtok, monkeypatch):
    post = Post()
    iid = _linked(conn, post, 3, 5)
    assert _watch(conn) == {str(iid): [3, 5]}
    iid2 = _linked(conn, post, 9)
    assert _watch(conn) == {str(iid): [3, 5], str(iid2): [9]}
    teammarks.link_issue(iid2, post=post, url=URL)                  # 두 번 불러도 한 번
    assert _watch(conn)[str(iid2)] == [9]


def test_a_failed_link_is_still_watched(conn, monkeypatch):
    iid = _linked(conn, Post(default=OSError("x")), 4)              # 못 적었어도 닫으면 처리함을 적어야 한다
    assert _watch(conn) == {str(iid): [4]}


def test_closing_the_issue_marks_done(conn, wtok, seen):
    post = Post()
    iid = _linked(conn, post, 3, 5)
    seen({3: "open", 5: "open"})
    teammarks.auto_tick(T0, post=post)
    assert _dones(post) == []                                        # 열려 있는 동안은 아무것도 안 한다
    tracker.update(conn, iid, state="done")
    teammarks.auto_tick(T0 + 60, post=post)
    assert _dones(post) == [(3, {"state": "done"}), (5, {"state": "done"})]
    assert post.calls[-1][2] == {"state": "done"} and post.calls[-1][1]["authorization"] == "Bearer esqlw_write"
    assert _watch(conn) == {}
    assert any(t.startswith("[팀 포털] 마크 #3·#5 를 「처리함」으로 적었다") for t in _logs(conn, iid))
    teammarks.auto_tick(T0 + 120, post=post)
    assert len(_dones(post)) == 2


def test_the_exact_request_body_is_only_the_state(conn, wtok, seen):
    seen({7: "open"})
    sent = []

    def post(url, headers, body, timeout):
        sent.append((url, body))
        return 200, json.dumps({"ok": True, "mark": {"id": 7, "state": "done", "issue": 1}}).encode()

    iid = _linked(conn, Post(), 7, state="done")
    teammarks.auto_tick(T0, post=post)
    assert sent == [(f"{URL}/ledger/api/team-marks/7", b'{"state": "done"}')]


def test_state_a_teammate_wrote_is_kept(conn, wtok, seen):
    post = Post()
    iid = _linked(conn, post, 3, 5, state="done")
    seen({3: "dropped", 5: "done"})
    teammarks.auto_tick(T0, post=post)
    assert _dones(post) == [] and _watch(conn) == {}


def test_only_the_open_marks_of_an_issue_are_written(conn, wtok, seen):
    post = Post()
    iid = _linked(conn, post, 3, 5, state="done")
    seen({3: "dropped", 5: "open"})
    teammarks.auto_tick(T0, post=post)
    assert _dones(post) == [(5, {"state": "done"})] and _watch(conn) == {}


def test_done_waits_for_the_token_and_logs_once(conn, tmp_path, seen):
    post = Post()
    iid = _linked(conn, post, 3, state="done")
    seen({3: "open"})
    for k in range(3):
        teammarks.auto_tick(T0 + 60 * k, post=post)
    assert _dones(post) == [] and _watch(conn) == {str(iid): [3]}
    lines = [t for t in _logs(conn, iid) if "「처리함」으로 적지 못했다" in t]
    assert len(lines) == 1 and "되적기 토큰 파일이 없다" in lines[0]
    (tmp_path / "link-token").write_text("esqlw_write\n")          # 열쇠가 생기면 그때 적는다
    teammarks.auto_tick(T0 + 600, post=post)
    assert _dones(post) == [(3, {"state": "done"})] and _watch(conn) == {}


def test_an_unreachable_portal_keeps_the_rest_for_next_time(conn, wtok, seen):
    iid = _linked(conn, Post(), 3, 5, state="done")
    seen({3: "open", 5: "open"})
    flaky = Post(answers={3: 200, 5: OSError("x")})
    teammarks.auto_tick(T0, post=flaky)
    assert _watch(conn) == {str(iid): [5]}                           # 적은 3 은 빠지고 못 적은 5 만 남는다
    teammarks.auto_tick(T0 + 60, post=flaky)
    assert len([t for t in _logs(conn, iid) if "적지 못했다" in t]) == 1
    teammarks.auto_tick(T0 + 120, post=Post())
    assert _watch(conn) == {}


def test_an_unreadable_portal_keeps_it_too(conn, wtok, monkeypatch):
    iid = _linked(conn, Post(), 3, state="done")
    monkeypatch.setattr(teammarks, "_http_fetch", Fake([], status=503))
    teammarks.auto_tick(T0, post=Post())
    assert _watch(conn) == {str(iid): [3]}


def test_reopened_issue_does_not_reopen_the_mark(conn, wtok, seen):
    post = Post()
    iid = _linked(conn, post, 3)
    seen({3: "open"})
    tracker.update(conn, iid, state="done")
    teammarks.auto_tick(T0, post=post)
    assert len(_dones(post)) == 1
    tracker.update(conn, iid, state="open")
    seen({3: "done"})
    teammarks.auto_tick(T0 + 60, post=post)
    assert len(_dones(post)) == 1                                   # 포털을 되돌리지 않는다


def test_reopened_before_the_tick_is_not_written(conn, wtok, seen):
    post = Post()
    iid = _linked(conn, post, 3)
    seen({3: "open"})
    tracker.update(conn, iid, state="done")
    tracker.update(conn, iid, state="open")
    teammarks.auto_tick(T0, post=post)
    assert _dones(post) == [] and _watch(conn) == {str(iid): [3]}
    tracker.update(conn, iid, state="done")
    teammarks.auto_tick(T0 + 60, post=post)
    assert len(_dones(post)) == 1


def test_old_pending_marks_are_not_watched(conn, wtok, seen):
    iid = _issue_with_marks(conn, 8, state="done")
    tracker.setting_set(conn, teammarks.PENDING_KEY, json.dumps({"8": iid}))
    seen({8: "open"})
    post = Post()
    teammarks.auto_tick(T0, post=post)
    assert post.calls == [] and _watch(conn) == {}
    assert _pending(conn) == {"8": iid}


def test_a_promoted_personal_number_follows_the_team_number(conn, wtok, seen, monkeypatch):
    import teampromote
    post = Post()
    old = _linked(conn, post, 3)
    new = _issue_with_marks(conn, 3, state="done", source="")
    seen({3: "open"})
    monkeypatch.setattr(teampromote, "promoted_to", lambda c, i: new if i == old else None)
    teammarks.auto_tick(T0, post=post)
    assert _dones(post) == [(3, {"state": "done"})] and _watch(conn) == {}


def test_a_deleted_issue_drops_off_the_list(conn, wtok, seen):
    iid = _linked(conn, Post(), 3)
    tracker.setting_set(conn, WATCH, json.dumps({str(iid): [3], "99999": [4]}))
    seen({3: "open"})
    teammarks.auto_tick(T0, post=Post())
    assert _watch(conn) == {str(iid): [3]}


def test_watching_runs_with_the_pull_switched_off(conn, wtok, seen):
    tracker.setting_set(conn, "mark.portal", "0")
    post = Post()
    iid = _linked(conn, post, 3, state="done")
    seen({3: "open"})
    teammarks.auto_tick(T0, post=post)
    assert len(_dones(post)) == 1


def test_a_bad_watch_value_is_ignored(conn, wtok):
    tracker.setting_set(conn, WATCH, "[1,")
    teammarks.auto_tick(T0, post=Post())
    tracker.setting_set(conn, WATCH, json.dumps({"x": [1], "5": "z", "6": [0, "q"]}))
    teammarks.auto_tick(T0 + 60, post=Post())
    assert _watch(conn) == {}


def test_promoting_an_inbox_group_puts_it_on_the_watch_list(conn, tok, wtok, monkeypatch):
    monkeypatch.setattr(teammarks, "_http_post", Post())
    _pull(conn, [_mark(1), _mark(2)], tok)
    gid = _team_groups(conn)[0]["id"]
    inbox.handle_promote(gid, {})
    assert _watch(conn) == {str(gid): [1, 2]}


def test_a_portal_issue_that_missed_the_watch_list_is_adopted_by_the_tick(conn, wtok, seen):
    """이슈는 섰는데 `link_issue` 가 지켜보기에 넣기 전에 죽었다 — 1분 고리가 메우고, 닫으면 한 번만 적는다."""
    import team_fixture
    team_fixture.joined(conn, login="bob")
    tracker.setting_set(conn, "team.srv.team.console_keeper", "bob")
    post = Post()
    iid = _issue_with_marks(conn, 3, 5)                              # 되적기·지켜보기 없이 선 포털 요청
    seen({3: "open", 5: "open"})
    assert _watch(conn) == {}
    teammarks.auto_tick(T0, post=post)
    assert _watch(conn) == {str(iid): [3, 5]} and _dones(post) == []
    tracker.update(conn, iid, state="done")
    teammarks.auto_tick(T0 + 60, post=post)
    assert _dones(post) == [(3, {"state": "done"}), (5, {"state": "done"})] and _watch(conn) == {}
    teammarks.auto_tick(T0 + 120, post=post)                         # 닫힌 이슈는 다시 안 들어온다
    assert len(_dones(post)) == 2 and _watch(conn) == {}


def test_only_the_keeper_console_adopts_portal_issues(conn, wtok, seen):
    iid = _issue_with_marks(conn, 3)
    teammarks.auto_tick(T0, post=Post())                             # 합류하지 않은 콘솔
    assert _watch(conn) == {}


def test_a_teammates_forged_portal_issue_is_not_adopted(conn, wtok, seen):
    """만든 사람이 내가 아닌 포털 요청 꼴 이슈는 지켜보기에 안 든다 — 닫혀도 그 마크를 「처리함」으로 적지 않는다."""
    import team_fixture
    team_fixture.joined(conn, login="bob")
    tracker.setting_set(conn, "team.srv.team.console_keeper", "bob")
    forged, mine = _issue_with_marks(conn, 3), _issue_with_marks(conn, 5)
    conn.execute("UPDATE issue SET created_login='carol' WHERE id=?", (forged,))
    conn.execute("UPDATE issue SET created_login='Bob' WHERE id=?", (mine,))
    conn.commit()
    assert teammarks.adopt_orphans(conn) == 1 and _watch(conn) == {str(mine): [5]}


def test_one_unreachable_issue_skips_the_network_for_the_rest_of_the_tick(conn, wtok):
    """닫힌 이슈 하나가 네트워크 사유로 멈추면 그 틱의 남은 닫힌 이슈는 포털을 부르지 않고 다음 틱으로 남긴다(로그는 이슈마다 한 번)."""
    a = _linked(conn, Post(), 3, state="done")
    b = _linked(conn, Post(), 5, state="done")
    down = Fake([], status=503)
    assert teammarks.settle_closed(conn, fetch=down, post=Post()) == 0
    assert len(down.calls) == 1
    assert _watch(conn) == {str(a): [3], str(b): [5]}
    teammarks.settle_closed(conn, fetch=down, post=Post())
    assert [len([t for t in _logs(conn, i) if "적지 못했다" in t]) for i in (a, b)] == [1, 1]


def test_one_bad_mark_does_not_stop_later_issues(conn, wtok):
    """한 마크의 답이 어긋나도(200 인데 상태가 열림) 그 마크만 남는다 — 번호 뒤 이슈는 같은 틱에 적힌다. 로그는 한 번."""
    a = _linked(conn, Post(), 3, state="done")
    b = _linked(conn, Post(), 5, state="done")
    good = Post()

    def post(url, headers, body, timeout):
        if url.rsplit("/", 1)[1] == "3":
            good.calls.append((url, headers, json.loads(body), timeout))
            return 200, json.dumps({"ok": True, "mark": {"id": 3, "state": "open"}}).encode()
        return good(url, headers, body, timeout)

    fetch = Fake([_mark(3), _mark(5)])
    assert teammarks.settle_closed(conn, fetch=fetch, post=post) == 1
    assert _watch(conn) == {str(a): [3]} and (5, {"state": "done"}) in _dones(good)
    assert [len([t for t in _logs(conn, i) if "적지 못했다" in t]) for i in (a, b)] == [1, 0]
    teammarks.settle_closed(conn, fetch=fetch, post=post)
    assert len([t for t in _logs(conn, a) if "적지 못했다" in t]) == 1
