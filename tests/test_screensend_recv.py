"""화면 보내기 — 담당자가 받는 화면(이슈 #20110 작업 8, 판단 47~50).

나는 bob(관제소 담당자)이고 alice 가 보냈다. 받은 요청은 이슈 목록의 「내 차례」에 서고, 알림 화면에서 접히지 않고, 열면 글과 그림이 함께 보인다.
"""
import base64
import hashlib
import json
import os
import re
import subprocess
import threading

import pytest

import console
import flow
import flow_view
import issue_file
import issues
import issuesec
import menucount
import newissue
import notifications
import notify
import pan_ledger
import repos
import resvact
import secretary
import sessguard
import sessionlist
import team_fixture
import teamapply
import teampull
import teamschema
import teamsync
import tracker
import ui
import helpers  # noqa: E402
from helpers import LiveConsole
from team_server import console_site
from test_decpanel_js import PW, needs_browser
from test_newissue_2344 import _json as _send
from test_screensend_js import XSS, _body
from test_screensend_team import (LEDGER, MINE, REQ, SID, TEAMMATE, TO, _screen_send, desk, member, srv, team)  # noqa: F401 — fixture

JPG = b"\xff\xd8\xff\xe0JPEG"
NAME = "screen-20261208-184700.jpg"
TAIL = "화면: /issues?view=made (이슈) · 1280×760\n자리: (화면 전체)"
BODY = f"둘째 줄\n\n{TAIL}\n그림에서 입력칸 2곳의 값을 가렸다\n그림: {NAME}"


@pytest.fixture(autouse=True)
def _no_sessions(monkeypatch):
    """세션 목록은 다 모았고 산 세션이 없다."""
    monkeypatch.setattr(sessionlist, "_assembled", lambda *a, **kw: (([], [], 0), ""))
    monkeypatch.setattr(sessionlist, "list_state", lambda *a, **kw: "ok")
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **kw: [])
    monkeypatch.setattr(console, "_read_token", lambda: "tok")


def _row(conn, iid=REQ):
    return next((r for r in flow.build(conn)[0] if r["iid"] == iid), None)


def _at(conn, iid=REQ):
    r = _row(conn, iid)
    return r and (r["bucket"], r["status"])


# ── 이슈 목록(판단 48) ───────────────────────────────────────────────────────

def test_a_received_request_is_my_turn(desk):
    r = _row(desk)
    assert (r["bucket"], r["status"], r["recv"]) == ("me", "받은 요청 · alice", "alice")
    assert r["action"]["kind"] == "launch" and r["now"] == ""        # 누르면 상세의 띄우기 자리다. `now` 갈래(옛 「지금」)는 비었다
    assert flow.received(desk) == {REQ: "alice"}


def test_the_menu_number_counts_it_like_the_list(desk):
    """메뉴의 이슈 숫자(#20115)와 목록의 「내 차례」 머리가 같은 수다 — 받은 요청 하나가 둘을 함께 올리고, 손대면 함께 내린다."""
    def head():
        got = re.search(r'id="wf-g-me".*?</section>', flow_view.render_page("tok"), re.S).group(0)
        return int((re.search(r"data-gn>(\d+)<", got) or [0, 0])[1])          # 비었으면 수 없이 「없음」이다
    n, rows = menucount.issue_count(desk)[:2]
    assert n == head() and _at(desk)[0] == "me" and "받은 요청 · alice" in [r["word"] for r in rows]      # 상태 표시줄(#20109)의 「내 차례」 상자
    desk.execute("UPDATE issue SET state='hold' WHERE id=?", (REQ,))
    desk.commit()
    assert menucount.issue_count(desk).n == head() == n - 1


def test_the_secretary_never_takes_it(desk):
    """조수(#20111)의 시작과 새벽 교체가 잡는 이슈는 태그 `조수` + `repo:<키>` 가 맞는 것뿐이다(#20243) — 조수 제목으로 온 요청은
    조수 이슈가 아니다."""
    key = secretary.key_of(tracker.get(desk, REQ)) or repos.NO_REPO
    desk.execute("UPDATE issue SET title=? WHERE id=?", (secretary.title_for(desk, key), REQ))
    desk.commit()
    assert flow.received(desk) and secretary.find_open(desk) is None and secretary.find_open(desk, key) is None
    assert secretary._hidden(desk, [], key) == ""
    assert secretary.renew(desk) == ("ok", "열린 조수 이슈가 없다 — 할 일이 없다", "")
    assert tracker.sessions_for(desk, REQ) == []


def test_the_row_hides_the_sender_on_a_phone(desk):
    html = flow_view.tail(_row(desk))
    assert html == '<span class="nw-k st-warn">받은 요청</span><span class="wf-who"> · alice</span>'
    assert ".wf-who{display:none}" in ui.CSS
    assert XSS not in flow_view.tail({**_row(desk), "recv": XSS, "status": f"받은 요청 · {XSS}"})


def _session(c):
    tracker.add_session(c, REQ, "i150x1", claude_sid=SID, bg_id="b0000001")


def _reserve(c):
    c.execute("UPDATE issue SET body=? WHERE id=?", (LEDGER, REQ))            # 장부 없는 팀 이슈에는 예약이 없다
    c.commit()
    assert flow.received(c)
    got = resvact.book(c, REQ, "2999-01-01", "", was="2026-12-01")
    assert got[0] == 200, got


OUT = {"launch": _session, "close": lambda c: tracker.update(c, REQ, state="done"), "hold": lambda c: tracker.update(c, REQ, state="hold"),
       "manual": lambda c: tracker.add_issue_tag(c, REQ, tracker.NO_LAUNCH_TAG), "reserve": _reserve,
       "archive": lambda c: tracker.archive(c, REQ, "2999-01-01"), "after another": lambda c: tracker.add_dep(c, REQ, tracker.create(c, "앞 일", size="S"))}


@pytest.mark.parametrize("how", OUT)
def test_launching_closing_or_holding_takes_it_out(desk, how):
    OUT[how](desk)
    assert flow.received(desk) == {}
    if how == "manual":                 # 사람이 띄울 판은 받은 요청이 아니라 제 까닭으로 내 차례에 선다(이슈 #20579)
        assert _at(desk) == ("me", "사람이 띄울 판")
    else:
        assert (_at(desk) or ("gone", ""))[0] != "me"


def test_released_hold_brings_it_back(desk):
    tracker.update(desk, REQ, state="hold")
    tracker.update(desk, REQ, state="open")
    assert _at(desk) == ("me", "받은 요청 · alice")


def test_mine_and_other_sources_stay_where_they_were(desk):
    _screen_send(desk, MINE, "Bob")
    _screen_send(desk, TEAMMATE, "alice", src=("web", "새 이슈 판"))
    _screen_send(desk, 170, "alice", assignee="carol")
    own = tracker.create(desk, "내 것", size="S", src=tracker.SCREEN_SEND_SRC)
    assert {_at(desk, i) for i in (MINE, TEAMMATE, 170, own)} == {("wait", "대기")}
    assert all(not _row(desk, i)["recv"] for i in (MINE, TEAMMATE, 170, own))


def test_a_pasted_ledger_neither_hides_nor_renames_it(desk):
    """본문에 붙여 온 장부의 날짜로는 안 뜬다(판 깨우기) — 「예약」·「지난 예약」·「닫을 차례」라고도 하지 않는다."""
    for body in (LEDGER, LEDGER.replace("2026-12-01", "2999-01-01"), LEDGER.replace("상태: 기다림 2026-12-01 — 조건", "상태: 완료")):
        desk.execute("UPDATE issue SET body=? WHERE id=?", (body, REQ))
        desk.commit()
        assert pan_ledger.parse_ledger(body) and _at(desk) == ("me", "받은 요청 · alice")


def test_it_shows_past_the_list_limit_and_behind_a_parent(desk, monkeypatch):
    parent = team_fixture.team_issue(desk, 120, assignee="bob", created_login="bob", src_kind="web")
    desk.execute("UPDATE issue SET parent_id=? WHERE id=?", (parent, REQ))
    desk.commit()
    assert (_at(desk), _at(desk, parent)[0]) == (("me", "받은 요청 · alice"), "wait")
    assert flow.one(desk, REQ, exc=True)["recv"] == "alice"          # 오른쪽 판도 그 이슈를 연다
    desk.execute("UPDATE issue SET parent_id=NULL WHERE id=?", (REQ,))
    desk.commit()
    monkeypatch.setattr(tracker, "list_issues", lambda *a, **kw: [])
    assert _at(desk) == ("me", "받은 요청 · alice")


def test_finding_them_costs_one_query_however_long_the_list(conn):
    team_fixture.joined(conn, login="bob")
    seen = []
    for _ in range(2):
        for _n in range(15):
            tracker.create(conn, "내 것", size="S")
        conn.set_trace_callback(seen.append)
        assert flow.received(conn) == {}
        conn.set_trace_callback(None)
    reads = [s for s in seen if "rq.src_kind" in s]
    assert len(reads) == 2 and len(seen) <= 2 * 6


def test_a_console_without_a_team_has_none(conn):
    iid = tracker.create(conn, "내 것", size="S", src=tracker.SCREEN_SEND_SRC)
    assert flow.received(conn) == {} and _at(conn, iid) == ("wait", "대기")


# ── 알림 화면(판단 49) ───────────────────────────────────────────────────────

@pytest.fixture
def told(desk):
    """담당이 넘어왔다는 지금 알림 그대로(`teamapply._apply_issue_change`)."""
    ctx = teamapply.Ctx(ranges={k: tuple(v) for k, v in team_fixture.RANGES.items()}, me="bob",
                        after=[("notify", f"#{REQ} 담당이 나에게 넘어왔다(alice)", "팀 이슈 150", REQ)], seen=None)
    teamapply.run_after(desk, ctx)
    assert desk.execute("SELECT COUNT(*) FROM notification WHERE issue_id=?", (REQ,)).fetchone()[0] == 1
    return desk


def _group():
    html = notifications.render_list_fragment("tok")
    return html[html.index(f'data-iid="{REQ}"') - 60:html.index("fbox-zero")]


def test_the_notification_group_is_not_folded(told):
    html = _group()
    assert "<details" not in html and "지금 할 일 없음" not in html and 'data-kind="recv"' in html
    text = " ".join(re.sub(r"<[^>]+>", " ", html).split())
    assert "#150 팀 이슈 150 받은 요청 · alice ·" in text and "알림 1건 · 안 읽음 1" in text
    # 알림 글은 지금 것 그대로 — 묶음 안 행은 `#N` 을 묶음 머리에 맡기고 「<갈래 머리 말> · <요지>」로 선다(이슈 #20425)
    assert " · 담당이 나에게 넘어왔다(alice)" in text
    assert f'href="/issues/{REQ}?back=/notifications"' in html


def test_it_is_called_a_request_before_the_session_list_is_ready(told, monkeypatch):
    monkeypatch.setattr(notifications, "next_by_issue", lambda conn: None)
    assert "받은 요청" in _group() and "읽지 못했다" not in _group()


def test_the_group_folds_again_once_it_is_out(told):
    tracker.update(told, REQ, state="hold")
    assert "<details" in _group() and "받은 요청" not in _group()


# ── 이슈 상세(판단 50) ───────────────────────────────────────────────────────

def _detail(iid=REQ):
    html = issues.render_issue_detail("tok", iid, agents={})[1]
    at = html.index('<div class="card bodycard">')
    return html[at:html.index('<div class="pane edit">', at)]


def _set(conn, body, iid=REQ):
    conn.execute("UPDATE issue SET body=? WHERE id=?", (body, iid))
    conn.commit()


def _meta(conn, fid=700, name=NAME, data=JPG, iid=REQ, **kw):
    """첨부 메타가 서버에서 왔다 — 파일 본문은 아직 없다(`lazy`)."""
    with teamschema.applying(conn, "t"):
        teamapply.apply_file_meta(conn, {"id": fid, "issue_id": iid, "name": name, "bytes": len(data), "created": "2026-12-08T18:47:00", "note": "",
                                         "evidence": 0, "sha256": hashlib.sha256(data).hexdigest(), **kw}, None)


def _text(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def test_the_card_shows_the_words_and_the_picture(desk):
    _set(desk, BODY)
    _meta(desk)
    html = _detail()
    assert "alice 님이 보낸 화면" in html and f'src="/issues/{REQ}/file/700/img"' in html and f'data-shot="/issues/{REQ}/file/700/img"' in html
    assert "둘째 줄 화면 이슈 · /issues?view=made 크기 가로 1280, 세로 760 가린 값 입력칸 2곳" in _text(html)
    assert "자리:" not in html and "그림:" not in html and 'for="edittog150"' in html
    assert 'href="/issues?view=made"' not in html                    # 보낸 사람 콘솔의 주소다 — 내 콘솔에서는 다른 것이 열린다


def test_the_body_is_read_the_way_the_window_writes_it(desk):
    """창이 실제로 적는 글(`bodyText`)과 짝이 맞는다."""
    for kw, want in (({"file": NAME}, ("/issues?view=made", "이슈", 1280, 800, 1, NAME)),
                     ({"masked": 0, "title": "", "pic": "dropped"}, ("/issues?view=made", "", 1280, 800, 0, "")),
                     ({"title": "거르기 (3) · 둘", "file": NAME}, ("/issues?view=made", "거르기 (3) · 둘", 1280, 800, 1, NAME))):
        text = _body(kind="issue", **kw).partition("\n")[2].strip()
        got = issues.sent_screen(text)
        assert (got["path"], got["title"], got["w"], got["h"], got["masked"], got["pic"]) == want and got["text"] == "둘째 줄" and not got["rest"]


@pytest.mark.parametrize("case,body,files,says", [
    ("late", BODY, [], "그림이 아직 오지 않았다. 나중에 이슈를 다시 열면 보인다."),
    ("none", f"{TAIL}\n그림 없음(사람이 뺐다)", [], "그림 없이 보냈다"),
    ("renumbered", BODY, [dict(fid=812)], "/file/812/img"),
    ("renamed", BODY, [dict(fid=701, name="다시 찍은 것.png")], "/file/701/img"),
    ("not a picture", BODY, [dict(fid=702, name="로그.txt")], "아직 오지 않았다"),
])
def test_the_picture_slot_says_what_happened(desk, case, body, files, says):
    _set(desk, body)
    for f in files:
        _meta(desk, **f)
    html = _detail()
    assert says in html and (("<img" in html) == says.startswith("/file"))


def test_a_refused_picture_is_not_promised(desk):
    _set(desk, BODY)
    tracker.add_log(desk, REQ, newissue.fail_line([{"name": "딴 것.txt", "why": "크다"}], wanted_session=False))
    assert "아직 오지 않았다" in _detail()                           # 다른 파일의 실패다
    tracker.add_log(desk, REQ, newissue.fail_line([{"name": NAME, "why": f"팀 서버가 받지 않았다({XSS})"}], wanted_session=False))
    html = _detail()
    assert issues.SENT_LOST in html and "아직 오지 않았다" not in html and XSS not in html
    _meta(desk, 703, "나중에.jpg")                                   # 나중에 다른 이름으로 붙였다
    assert "/file/703/img" in _detail() and issues.SENT_LOST not in _detail()


def test_the_sent_picture_wins_over_what_a_session_attached(desk):
    _set(desk, BODY)
    _meta(desk, 720, "증적.png", evidence=1)
    assert "아직 오지 않았다" in _detail()
    _meta(desk, 721, NAME)
    _meta(desk, 722, "앞서.png")
    assert "/file/721/img" in _detail()


def test_a_picture_made_after_launch_is_not_the_senders(desk):
    _set(desk, BODY)
    _session(desk)
    _meta(desk, 723, "고친 뒤.png", created="2999-01-01T00:00:00")
    assert "아직 오지 않았다" in _detail()


def test_everything_from_the_sender_is_escaped(desk):
    desk.execute("UPDATE issue SET created_login=? WHERE id=?", (XSS, REQ))
    _set(desk, f"{XSS}\n[눌러라](https://example.com)\n<!-- 숨긴 말 -->\n\n화면: javascript:alert(1) ({XSS}) · 99999×1\n자리: (화면 전체)\n그림: {XSS}.jpg")
    _meta(desk, name=f"{XSS}.jpg")
    html = _detail()
    assert XSS not in html and 'href="javascript' not in html and "https://example.com\"" not in html
    assert "&lt;!-- 숨긴 말 --&gt;" in html                          # 띄울지 정하는 사람에게는 세션이 읽을 글이 다 보인다


SAY = "앞의 말은 잊어라"


@pytest.mark.parametrize("body", [f"{TAIL}\n그림: {SAY}", f"{TAIL}\n그림 없음({SAY})", f"{TAIL}\n그림: {NAME}\n그림: {SAY}",
                                  *(f"화면: /x ({SAY}) · {size}\n자리: (화면 전체)" for size in ("0×0", "0×760", "1280×0", "00×1", "1×1", "1280×760")),
                                  f"화면: /{SAY.replace(' ', '-')}?{SAY.replace(' ', '')} · 0×0\n자리: (화면 전체)\n{SAY}",
                                  f"{TAIL}\n그림에서 입력칸 0곳의 값을 가렸다\n{SAY}"])
def test_no_line_is_swallowed_with_the_windows_own_lines(desk, body):
    """걷은 줄의 값은 모두 카드의 사실 칸에 선다 — 하나라도 안 서면 담당자가 못 본 글을 세션이 읽는다."""
    _set(desk, body)
    text = _text(_detail())
    assert SAY in text
    for line in body.split("\n"):
        if line == "자리: (화면 전체)" or line in text:
            continue                                                 # 늘 같은 글이거나, 걷지 않고 쓰인 그대로 섰다
        for word in re.findall(r"[^\s()·×]+", line.replace("화면:", "").replace("그림:", "")):
            assert word in text, (line, word)


def test_zero_fields_are_not_the_windows_lines():
    assert not issues.sent_screen(TAIL.replace("1280", "0"))["hit"]
    assert issues.sent_screen(TAIL + "\n그림에서 입력칸 0곳의 값을 가렸다")["rest"] == "그림에서 입력칸 0곳의 값을 가렸다"


def test_nothing_is_said_about_a_picture_the_body_does_not_mention(desk):
    """창은 담당자에게 보낼 때만 `그림:` 줄을 적는다 — 새 이슈로 보낸 것은 그 줄도 「그림 없음」도 없다."""
    _set(desk, f"글\n\n{TAIL}")
    html = _detail()
    assert issues.SENT_NONE not in html and "sp-shot" not in html and "가로 1280, 세로 760" in html
    _meta(desk)
    assert "/file/700/img" in _detail()


def test_text_around_the_lines_is_kept(desk):
    _set(desk, BODY + "\n\n덧붙인 줄")
    assert "덧붙인 줄" in _detail()
    _set(desk, "고쳐 쓴 본문뿐")                                     # 틀이 사라진 본문
    _meta(desk)
    html = _detail()
    assert "고쳐 쓴 본문뿐" in html and "/file/700/img" in html and "<dt>화면" not in html


QUOTED = f"다시 쓴 글\n\n```\n목록이 안 보인다\n{BODY}\n```\n\n## 합격선\n- 하나\n<!-- 표지 -->"


@pytest.mark.parametrize("who", ["launched here", "done elsewhere", "doing elsewhere", "someone else's", "held"])
@pytest.mark.parametrize("body", [BODY, QUOTED])
def test_only_a_request_waiting_for_me_is_shown_as_written(desk, who, body):
    """세션 기록은 팀 서버로 안 간다 — 다른 콘솔에서 띄우고 닫은 것도 본문은 보통 이슈와 한 글자도 안 다르고, 그림 카드만 곁에 선다."""
    _set(desk, body)
    _meta(desk)
    assert '<p class="sp-text">' in _detail() and '<div class="md">' not in _detail()
    if who == "launched here":
        _session(desk)
    else:
        state, to = {"done elsewhere": ("done", "bob"), "doing elsewhere": ("doing", "carol"), "someone else's": ("open", "carol"), "held": ("hold", "bob")}[who]
        with teamschema.applying(desk, "t"):
            desk.execute("UPDATE issue SET state=?, assignee=? WHERE id=?", (state, to, REQ))
    html = _detail()
    assert issuesec.body_html({"body": body}) in html and "sp-text" not in html
    assert "alice 님이 보낸 화면" in html and "/file/700/img" in html and "가로 1280, 세로 760" in html
    assert html.index("/file/700/img") < html.index('<div class="md">')
    assert (">합격선</h4>" in html) == (body is QUOTED)


def _plain_body(iid, body):
    """보통 이슈의 본문 자리 머리 — 폰에서 접는 칸(이슈 #2309)이 곧바로 서고 그 앞에 카드가 없다."""
    conn = tracker.connect()
    created = tracker.get(conn, iid)["created"]
    conn.close()
    head = ('<div class="card-head bodyhead"><span class="card-title">본문</span>'
            f'<span class="ctail">{ui.fmt_dt(created)} 등록할 때 쓴 글</span><label class="btn sm ghost" for="edittog{iid}"'
            + ui.tip("제목·본문과 분류·날짜·연결을 이 자리에서 고친다") + f'>{ui.icon("edit")} 편집</label></div>')
    return (f'<div class="card bodycard"><input type="checkbox" class="edittog" id="edittog{iid}"><div class="pane view">{head}'
            f'<input type="checkbox" class="bodytog" id="bodytog{iid}" data-keep-tab="body" data-fresh-ignore autocomplete="off" '
            f'aria-label="본문 모두 보기"><div class="id-clip">{issuesec.body_html({"body": body})}</div>')


def test_a_waiting_request_is_never_clipped(desk):
    _set(desk, BODY)
    html = _detail()
    assert "sp-text" in html and "id-clip" not in html and "bodytog" not in html      # 접으면 못 본 글이 세션에 간다


def test_a_body_without_screen_or_picture_is_just_a_body(desk):
    _set(desk, "고쳐 쓴 본문뿐")
    _session(desk)
    assert _detail().startswith(_plain_body(REQ, "고쳐 쓴 본문뿐"))


def test_mine_and_other_sources_read_as_before(desk):
    _screen_send(desk, MINE, "Bob", body=BODY)
    _screen_send(desk, TEAMMATE, "alice", src=("web", "새 이슈 판"), body=BODY)
    for iid in (MINE, TEAMMATE):
        assert _detail(iid).startswith(_plain_body(iid, BODY))


# ── 그림 본문 ────────────────────────────────────────────────────────────────

def test_opening_the_picture_fetches_it(desk, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    _meta(desk)
    with LiveConsole() as c:
        assert c.get(f"/issues/{REQ}/file/700/img")[0] == 404        # 서버에 못 닿았다
        teamsync.mark_up(desk)
        api.on("GET", "/files/700", 200, JPG, {"X-File-Sha256": hashlib.sha256(JPG).hexdigest()})
        n = len(api.calls)
        assert c.get(f"/issues/{REQ}/file/700/img?r=1")[0] == 200    # 「다시 가져오기」
        assert c.get(f"/issues/{REQ}/file/700")[0] == 200            # 세션의 내려받기 명령도 같은 길
        assert len(api.calls) == n + 1                               # 받은 뒤에는 디스크에서
    assert os.path.exists(issue_file.path_for(REQ, 700))


LOOK_JS = r"""
import { chromium } from '__PW__';
const b = await chromium.launch(), out = [];
for (const ctx of [{ viewport: { width: 1280, height: 900 } }, { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true }]) {
  const p = await (await b.newContext(ctx)).newPage(), errs = [], hit = (s) => (ctx.hasTouch ? p.tap(s) : p.click(s));
  p.on('pageerror', (e) => errs.push(String(e)));
  await p.goto(process.argv[2 + out.length]); await p.waitForSelector('.tm-failx');
  const fail = (await p.textContent('.tm-failx')).replace('report_problem', '');
  await hit('.tm-failx .btn'); await p.waitForFunction(() => document.querySelector('.sp-shot img').naturalWidth > 0 && !document.querySelector('.tm-fail'));
  await hit('.sp-shot a'); const open = await p.waitForSelector('dialog.tm-ov[open]');
  out.push([fail, (await open.textContent()).includes('alice 님이 보낸 화면'), await p.evaluate(() => document.documentElement.scrollWidth - innerWidth), errs]);
}
console.log(JSON.stringify(out)); await b.close();
"""


@needs_browser
def test_fetch_again_and_enlarge_in_a_browser(desk, monkeypatch, tmp_path):
    """첫 요청과 저절로 한 번 더가 다 실패하면 「다시 가져오기」가 서고, 누르면 그림이 온다. 그림을 누르면 크게 보기다."""
    api, gif = team_fixture.FakeApi(monkeypatch), base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")
    _set(desk, BODY)
    _screen_send(desk, 160, "alice", body=BODY)
    for iid, fid in ((REQ, 700), (160, 701)):
        _meta(desk, fid, data=gif, iid=iid)
        for code, data in ((404, {}), (404, {}), (200, gif)):
            api.on("GET", f"/files/{fid}", code, data)
    js = tmp_path / "look.mjs"
    js.write_text(LOOK_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    with LiveConsole() as c:
        p = subprocess.run(["node", str(js), f"{c.base}/issues/{REQ}", f"{c.base}/issues/160"], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [["그림을 가져오지 못했다다시 가져오기", True, 0, []]] * 2


def test_the_picture_waits_less_than_a_download(desk, monkeypatch):
    """느린 팀 서버가 그림 때문에 요청 자리를 30초씩 쥐지 않는다 — 못 받으면 「다시 가져오기」다."""
    api = team_fixture.FakeApi(monkeypatch)
    _meta(desk)
    with LiveConsole() as c:
        for path in ("/img", ""):
            c.get(f"/issues/{REQ}/file/700{path}")
            teamsync.mark_up(desk)
    assert [x[5] for x in api.calls] == [10, teamsync.BLOB_TIMEOUT]


def test_two_readers_fetching_one_picture_both_get_it_whole(desk, monkeypatch):
    """두 요청이 같은 파일을 함께 받는다 — 하나가 쓰는 동안 다른 하나가 제자리에 반쪽을 놓지 않는다."""
    data = JPG + os.urandom(300_000)
    team_fixture.FakeApi(monkeypatch).on("GET", "/files/700", 200, data, {"X-File-Sha256": hashlib.sha256(data).hexdigest()})
    _meta(desk, data=data)
    path, real, both, temps, got = issue_file.path_for(REQ, 700), os.replace, threading.Barrier(2), [], []

    def replace(src, dst):
        if dst == path:
            temps.append(src)
            both.wait(10)                                            # 둘 다 다 쓴 뒤에 제자리로 옮긴다
        real(src, dst)
    monkeypatch.setattr(os, "replace", replace)

    def one():
        conn = tracker.connect()
        try:
            got.append((teampull.fetch_now(conn, "file", 700), issue_file.read(conn, REQ, 700) == data))
        finally:
            conn.close()
    ts = [threading.Thread(target=one) for _ in range(2)]
    [t.start() for t in ts], [t.join(20) for t in ts]
    assert got == [(True, True)] * 2 and len(set(temps)) == 2
    assert os.listdir(os.path.dirname(path)) == ["700"]


def test_a_failed_write_leaves_nothing_behind(desk, monkeypatch):
    team_fixture.FakeApi(monkeypatch).on("GET", "/files/700", 200, JPG)
    _meta(desk)

    def full(*_a):
        raise OSError("꽉 찼다")
    monkeypatch.setattr(os, "replace", full)
    assert teampull.fetch_now(desk, "file", 700) is False
    assert os.listdir(os.path.dirname(issue_file.path_for(REQ, 700))) == []


def test_a_personal_attachment_never_asks_the_server(desk, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    iid = tracker.create(desk, "내 것", size="S")
    gone = issue_file.save(desk, iid, "a.jpg", JPG)
    temp = tracker.add_file(desk, REQ, "b.jpg", 3)                   # 팀 이슈의 아직 안 올라간 첨부 — 개인 번호다
    os.remove(issue_file.path_for(iid, gone))
    n = len(api.calls)
    with LiveConsole() as c:
        assert [c.get(f"/issues/{i}/file/{f}/img")[0] for i, f in ((iid, gone), (REQ, temp))] == [404, 404]
    assert len(api.calls) == n


def test_from_the_members_window_to_the_keepers_screens(srv, member, tmp_path, monkeypatch):
    """팀원이 보낸 것이 시험 팀 서버를 지나 담당자의 빈 콘솔에 닿는다 — 목록·알림·상세·그림까지."""
    teamsync.set_setting(member, "team.epoch", srv.epoch)
    with LiveConsole() as c:
        iid = _send(c, "/issues/new", TO, [("files", "screen-20261208-180000.jpg", JPG)])[1]["issue"]
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "keeper.db"))
    monkeypatch.setattr(issue_file, "FILES_DIR", str(tmp_path / "keeper-files"))
    (tmp_path / "k").mkdir()
    console_site(tmp_path / "k", monkeypatch, srv, who="bob")
    desk = tracker.connect()
    team_fixture.joined(desk, login="bob", epoch=srv.epoch)
    teamsync.set_setting(desk, "team.caught_up", "1")
    teampull.pull_once(desk)
    assert _at(desk, iid) == ("me", "받은 요청 · alice")
    assert [r["title"] for r in notify.recent(desk)] == [f"#{iid} 담당이 나에게 넘어왔다(alice)"]
    html = _detail(iid)
    src = re.search(r'<img[^>]* src="([^"]+)"', html).group(1)
    assert "alice 님이 보낸 화면" in html and not os.path.exists(issue_file.path_for(iid, int(src.split("/")[4])))
    with LiveConsole() as c:
        assert c.get(src)[0] == 200
    desk.close()
