"""요청 카드(이슈 #20494 판 2 Task 6) — 이슈 화면 첫머리의 팀원 요청 카드와 그 폼(`askcard`).

카드는 팀 서버의 `GET /asks/<번호>` 를 짧게 읽어 그리고, 못 닿으면 사본(`team_ask`·결정·로그)으로 그리되 단추를 끈다(계획 결정 8).
폼은 사람이 화면에서 누른 것만 받는다 — 명령·세션 머리는 403, 서버에 못 닿으면 쌓지 않고 503 이다. 서버는 하위 프로세스로 띄운 시험
팀 서버(`team_server.ServerProc`)이고 콘솔은 bob(받은 사람)이다. 상태 × 역할 표는 서버 없이 카드 그리기만 잰다."""
import json
import re
import urllib.error
import urllib.parse
import urllib.request

import pytest

import askcard
import askweb
import team_fixture
import teampull
import teamsync
import tracker
from team_server import ServerProc, console_site

ITEMS = [{"kind": "fact", "title": "users 표가 있나?"},
         {"kind": "person", "title": "옛 표를 지워도 되나?", "options": ["된다", "안 된다"]}]
WEB = {"kind": "web"}
_OPS = iter(range(1, 10_000))


def _op():
    return f"t6-op-{next(_OPS)}"


# ── 시험 팀 서버와 bob 의 콘솔 ─────────────────────────────────────────────

@pytest.fixture
def srv(tmp_path, monkeypatch):
    s = ServerProc(tmp_path)
    console_site(tmp_path, monkeypatch, s, who="bob")
    yield s
    s.close()


@pytest.fixture
def bob(srv):
    c = tracker.connect()
    team_fixture.joined(c, login="bob", epoch=srv.epoch)
    yield c
    c.close()


def call(srv, who, method, path, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(srv.url + "/api/v1" + path, method=method, data=data,
                                 headers={"Authorization": f"Bearer {srv.tokens[who]}", "Content-Type": "application/json",
                                          "X-Watchdog-Epoch": srv.epoch})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def send_ask(srv, items=ITEMS, **kw):
    """alice 가 bob 에게 요청을 보낸다 → 요청(이슈) 번호."""
    body = {"to": "bob", "title": "DB 변경 네 문장 확인", "body": "select 1;", "repo": "edge", "items": items, **kw}
    code, out = call(srv, "alice", "POST", "/asks/drafts", {"op_id": _op(), **body})
    assert code == 201, out
    d = out["draft"]
    code, out = call(srv, "alice", "POST", f"/asks/drafts/{d['id']}/send", {"op_id": _op(), "rev": d["rev"], "src": WEB})
    assert code == 201, out
    return out["ask"]["issue_id"]


def server_ask(srv, iid):
    code, out = call(srv, "alice", "GET", f"/asks/{iid}")
    assert code == 200, out
    return out["ask"]


def answer_lines(srv):
    db = srv.db()
    try:
        return db.execute("SELECT COUNT(*) FROM team_change WHERE entity='decision' AND op='answer'").fetchone()[0]
    finally:
        db.close()


@pytest.fixture
def ask(srv, bob):
    """bob 에게 온 요청 하나 — 사본까지 받았다."""
    iid = send_ask(srv)
    teampull.pull_once(bob)
    assert tracker.is_ask(bob, iid)
    return iid


def card_of(iid):
    code, html = askcard.render("tok", iid, back="")
    assert code == 200
    return html


def seqs_of(srv, iid):
    return [q["seq"] for q in server_ask(srv, iid)["questions"]]


def answer_form(srv, iid, op_id="pcA0001-rf-aaaaaaaaaaaa", **extra):
    s1, s2 = seqs_of(srv, iid)
    return {"do": ["answer"], "op": [op_id], "q": [str(s1), str(s2)], f"a-{s1}": ["있다 — users 표"], f"o-{s2}": ["1"],
            f"a-{s2}": [""], **extra}


# ── 카드 그리기 ───────────────────────────────────────────────────────────

def test_card_hides_status_quo_and_groups_by_round(ask):
    html = card_of(ask)
    assert 'id="ask-card"' in html and html.count('id="ask-card"') == 1
    assert "현 상태 유지" not in html
    assert "1차" in html and "users 표가 있나?" in html and "된다" in html
    assert "→" in html and "답 기다림" in html                   # 맨 위 줄 「보낸 사람 → 받은 사람 · 상태 · 기한」


def test_answer_draft_is_prefilled_with_its_mark(srv, ask):
    s1 = seqs_of(srv, ask)[0]
    code, out = call(srv, "bob", "POST", f"/asks/{ask}/draft",
                     {"op_id": _op(), "answers": [{"seq": s1, "answer": "있다 — migrations/0042.sql 12행"}]})
    assert code in (200, 201), out
    html = card_of(ask)
    assert "Claude 초안" in html and "있다 — migrations/0042.sql 12행" in html
    assert f'name="rev" value="{out["draft"]["rev"]}"' in html


def test_script_in_teammate_text_is_escaped(srv, bob):
    iid = send_ask(srv, title="<script>alert(1)</script> 확인",
                   items=[{"kind": "fact", "title": "<img src=x onerror=alert(2)>"}], body="<b>굵게</b>")
    teampull.pull_once(bob)
    html = card_of(iid)
    assert "<script>alert(1)" not in html and "&lt;script&gt;alert(1)" in html
    assert "<img src=x" not in html and "<b>굵게" not in html


def test_unreachable_server_draws_from_the_copy_with_buttons_off(srv, ask):
    srv.stop()
    html = card_of(ask)
    assert "팀 서버에 닿지 않아 답을 보낼 수 없다" in html
    assert "users 표가 있나?" in html and "현 상태 유지" not in html
    buttons = re.findall(r"<button[^>]*>", html)
    assert buttons and all("disabled" in b for b in buttons)


def test_not_an_ask_is_an_empty_fragment(bob):
    iid = tracker.create(bob, "보통 이슈", size="S")
    assert askcard.render("tok", iid, back="") == (200, "")
    assert askcard.render("tok", 999_999, back="")[0] == 404


# ── 상태 × 역할 — 단추 ─────────────────────────────────────────────────────

def _view(state, back_count=0):
    q1 = {"seq": 1, "kind": "fact", "round": 1, "title": "표가 있나?", "body": "", "options": [], "state": "open", "answer": "",
          "answer_opt": None, "answered_login": "", "answered_at": None}
    q2 = {**q1, "seq": 2, "kind": "person", "title": "지워도 되나?", "options": ["된다", "안 된다"]}
    if state in ("answered", "closed"):
        q1 = {**q1, "state": "answered", "answer": "있다", "answered_login": "bob", "answered_at": "2026-12-18T10:00:00"}
        q2 = {**q2, "state": "answered", "answer": "된다", "answer_opt": 1, "answered_login": "bob", "answered_at": "2026-12-18T10:00:00"}
    return {"issue_id": 7, "from": "alice", "to": "bob", "state": state, "due_at": "2026-12-20T17:00:00", "back_count": back_count,
            "items": [{"seq": 1, "kind": "fact", "round": 1}, {"seq": 2, "kind": "person", "round": 1}], "visible": "all",
            "viewers": [], "sent_at": "2026-12-18T09:00:00", "turned_at": "2026-12-18T09:00:00", "files": [], "title": "DB 확인",
            "body": "근거", "repo": "edge", "overdue": False, "questions": [q1, q2], "notes": []}


BUTTONS = {
    ("waiting", "bob"): {"answer": "답 보내기", "ask_back": "되묻기", "decline": "지금은 답하지 못한다"},
    ("waiting", "alice"): {"withdraw": "거두기"},
    ("asked_back", "alice"): {"resend": "다시 보내기", "withdraw": "거두기"},
    ("answered", "alice"): {"close": "확인하고 끝내기", "ask_more": "다시 묻기"},
    ("declined", "alice"): {"close": "확인하고 끝내기"},
}


@pytest.mark.parametrize("state", ["waiting", "asked_back", "answered", "declined", "closed"])
@pytest.mark.parametrize("me", ["alice", "bob", "carol"])
def test_buttons_follow_state_and_role(state, me):
    html = askcard.card(_view(state), me=me, token="tok", back="")
    got = dict(re.findall(r'<button[^>]*name="do" value="([a-z_]+)"[^>]*>(?:<[^>]+>[^<]*</[^>]+>\s*)?([^<]+)</button>', html))
    want = BUTTONS.get((state, me), {})
    assert {k: v.strip() for k, v in got.items()} == want
    assert ("<form" in html) == bool(want)                       # 볼 수만 있는 사람·끝난 요청은 폼이 없다
    assert "현 상태 유지" not in html


def test_back_limit_hides_ask_back_and_says_why():
    html = askcard.card(_view("waiting", back_count=3), me="bob", token="tok", back="")
    assert 'value="ask_back"' not in html and "세 번까지" in html
    html = askcard.card(_view("answered", back_count=3), me="alice", token="tok", back="")
    assert 'value="ask_more"' not in html and 'value="close"' in html


def test_notes_sit_under_their_round_and_files_show_days_left():
    v = _view("waiting")
    v["questions"].append({**v["questions"][0], "seq": 3, "round": 2, "title": "행 수는?"})
    v["questions"][0].update(state="answered", answer="있다", answered_at="2026-12-18T10:00:00")
    v["questions"][1].update(state="answered", answer="된다", answered_at="2026-12-18T10:00:00")
    v["notes"] = [{"at": "2026-12-18T09:30:00", "by": "bob", "kind": "ask_back", "text": "어느 DB?"},
                  {"at": "2026-12-18T11:00:00", "by": "bob", "kind": "ask_back", "text": "운영인가?"}]
    v["files"] = [{"id": 3, "name": "plan.sql", "bytes": 2048, "expires": 4_102_444_800}, {"id": 4, "name": "old.log", "bytes": 10, "expires": 1}]
    html = askcard.card(v, me="bob", token="tok", back="")
    r2, r1 = html.index("2차 — 다시 물음"), html.index("1차")
    assert r2 < html.index("운영인가?") < r1 < html.index("어느 DB?")       # 이번 차수가 위, 메모는 그 차수 아래
    assert "[되묻기]" in html and "plan.sql" in html and "일 남음" in html and "기한이 지났다" in html
    assert "/ask/7/file/3" in html and "/ask/7/file/4" not in html          # 지난 파일은 링크가 없다


# ── 폼(공 넘기기) ──────────────────────────────────────────────────────────

def test_session_or_cli_src_is_refused_before_the_server(srv, ask):
    for src in (("cli", "team-ask", ""), ("web", "POST /issues/1/ask-turn", "ab12cd34")):
        code, _body, loc = askcard.handle_post(ask, answer_form(srv, ask), src)
        assert (code, loc) == (403, None)
    assert server_ask(srv, ask)["state"] == "waiting"


def test_same_op_id_twice_is_one_answer(srv, ask):
    web = ("web", f"POST /issues/{ask}/ask-turn", "")
    first = askcard.handle_post(ask, answer_form(srv, ask), web)
    assert first[0] == 303 and first[2].endswith(f"/issues/{ask}#ask-card")
    n = answer_lines(srv)
    assert n == 2 and server_ask(srv, ask)["state"] == "answered"
    form = answer_form(srv, ask)
    again = askcard.handle_post(ask, form, web)                    # 응답이 끊겨 다시 누른 같은 폼 — 서버가 재생한다
    assert again[0] == 303 and again[2] == first[2] and answer_lines(srv) == n


def test_server_down_refuses_and_queues_nothing(srv, ask, bob):
    form = answer_form(srv, ask, op_id="pcA0001-rf-bbbbbbbbbbbb")
    srv.stop()
    code, body, loc = askcard.handle_post(ask, form, ("web", "", ""))
    assert (code, loc) == (503, None) and "팀 서버에 닿지 않아" in body
    assert 'value="pcA0001-rf-bbbbbbbbbbbb"' in body               # 나갔는지 모르니 같은 op_id 로 다시 누른다
    assert "있다 — users 표" in body                                # 친 글은 그대로
    assert bob.execute("SELECT COUNT(*) FROM sync_outbox").fetchone()[0] == 0


def test_secret_in_answer_is_stopped_before_the_server(srv, ask, monkeypatch):
    value = "s3cr3t-" + "Q" * 12
    monkeypatch.setattr(askweb, "_rules", lambda: [("pc-secret", re.compile(re.escape(value)))])
    form = answer_form(srv, ask)
    s1 = seqs_of(srv, ask)[0]
    form[f"a-{s1}"] = [f"있다\n비번은 {value}"]
    posts = []
    real = teamsync.api

    def spy(conn, method, path, **kw):
        if method == "POST":
            posts.append(path)
        return real(conn, method, path, **kw)
    monkeypatch.setattr(teamsync, "api", spy)
    code, body, loc = askcard.handle_post(ask, form, ("web", "", ""))
    assert (code, loc, posts) == (422, None, [])
    alert = body[body.index('role="alert"'):]
    alert = alert[:alert.index("</div>")]
    assert value not in alert and f"답 {s1}" in alert and "2번째 줄" in alert
    assert 'name="local_ok"' in body                                # 사람이 「비밀값이 아니다」로 넘긴다(P9)
    assert server_ask(srv, ask)["state"] == "waiting"


def test_server_refusal_shows_why_and_keeps_typed_text(srv, ask):
    form = answer_form(srv, ask)
    s1, s2 = seqs_of(srv, ask)
    form[f"a-{s1}"] = [""]                                          # 빈 답 — 서버 422 incomplete
    code, body, loc = askcard.handle_post(ask, form, ("web", "", ""))
    assert (code, loc) == (422, None) and "빈 칸" in body
    assert f'name="o-{s2}" value="1" checked' in body
    assert 'value="pcA0001-rf-aaaaaaaaaaaa"' not in body             # 서버가 거절한 폼은 새 op_id 로 다시 누른다


# ── 콘솔 라우트·이슈 화면·일반 결정 답 길 ──────────────────────────────────────

@pytest.fixture
def handler(ask, monkeypatch):
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        yield c


def _post(handler, path, form, headers=None, token="tok"):
    body = urllib.parse.urlencode({**form, "token": [token]}, doseq=True).encode()
    return handler.request("POST", path, {"Content-Type": "application/x-www-form-urlencoded", **(headers or {})}, body)


def test_card_is_the_first_thing_and_hides_status_quo(ask, handler):
    code, html = handler.get(f"/issues/{ask}")
    assert code == 200 and html.index('id="ask-card"') < html.index('class="card bodycard')
    assert f"/issues/{ask}/ask-card?back=" in html
    code, card = handler.get(f"/issues/{ask}/ask-card?back=")
    assert code == 200 and card.lstrip().startswith('<div class="card askcard" id="ask-card"')
    assert "현 상태 유지" not in card and 'value="answer"' in card


def test_ordinary_issue_has_no_card_slot(bob, handler):
    iid = tracker.create(bob, "보통 이슈", size="S")
    code, html = handler.get(f"/issues/{iid}")
    assert code == 200 and 'id="ask-card"' not in html
    assert handler.get(f"/issues/{iid}/ask-card")[0] == 200


def test_turn_refuses_cli_and_session_headers(srv, ask, handler):
    form = answer_form(srv, ask)
    for hdr in ({"X-Watchdog-Src": "cli:team-ask"}, {"X-Watchdog-Session": "ab12cd34"}, {"X-Watchdog-Src": "batch"}):
        assert _post(handler, f"/issues/{ask}/ask-turn", form, hdr)[0] == 403
    assert _post(handler, f"/issues/{ask}/ask-turn", form, token="wrong")[0] == 403
    assert server_ask(srv, ask)["state"] == "waiting"
    code, head, _ = _post(handler, f"/issues/{ask}/ask-turn", form)
    assert code == 303 and head["location"].endswith(f"/issues/{ask}#ask-card")
    assert server_ask(srv, ask)["state"] == "answered"


def test_generic_answer_on_an_ask_issue_is_409(srv, ask, bob):
    import decisions
    did = bob.execute("SELECT id FROM issue_decision WHERE issue_id=? ORDER BY seq", (ask,)).fetchone()[0]
    code, body, loc = decisions.handle_answer(did, {"text": ["있다"]})
    assert (code, loc) == (409, None) and "팀원 요청의 물음은 요청 카드에서 답한다" in body and f"/issues/{ask}#ask-card" in body
    code, obj, loc = decisions.handle_answers(ask, {"d": [str(did)], f"d{did}_text": ["있다"]})
    assert (code, loc) == (409, None) and "요청 카드에서 답한다" in obj["error"] and obj["card"].endswith(f"/issues/{ask}#ask-card")
    assert bob.execute("SELECT state FROM issue_decision WHERE id=?", (did,)).fetchone()[0] == "open"
    assert server_ask(srv, ask)["state"] == "waiting"


def test_decision_lists_on_an_ask_issue_point_at_the_card(ask, bob, handler):
    import decisions
    import issues
    did = bob.execute("SELECT id FROM issue_decision WHERE issue_id=? ORDER BY seq", (ask,)).fetchone()[0]
    html = issues.decision_card("tok", ask, "/issues")
    assert "요청 카드에서 답하기" in html and "<form" not in html
    code, page = handler.get("/decisions")
    assert code == 200 and f"/issues/{ask}#ask-card" in page and f"/issues/{ask}/talk#dec" not in page
    code, page = handler.get("/decisions?f=all")
    group = page[page.index(f'data-iid="{ask}"'):]
    assert "요청 카드에서 답하기" in group and f"/decisions/{did}/answer" not in group
    assert decisions.focus_redirect({"d": [str(did)]}) == f"/issues/{ask}#ask-card"


def test_talk_pane_on_an_ask_issue_links_to_the_card(ask, handler):
    """대화 면(결정 카드 자리 `decision_panel.talk_card` ← `talkview._deccard_html`)은 요청이면 결정 카드와 띠 대신 링크 한 줄이다."""
    import talkview
    code, page = handler.get(f"/issues/{ask}/talk")
    assert code == 200 and 'class="tk-ask"' in page and f"/issues/{ask}#ask-card" in page
    assert 'id="deccard"' not in page and 'class="tk-dec"' not in page
    assert talkview.render_deccard("tok", ask, agents={}) == (200, "")


def test_hit_line_survives_a_non_integer_line():
    """서버가 정수 아닌 `line` 을 줘도 500 이 아니라 줄 번호 없이 그린다(판정 F-3)."""
    import askcard
    for bad in ("x", None, 2.5, [1], {"a": 1}, True):
        out = askcard._hit_line({"where": "본문", "line": bad, "rule": "secret:x"})
        assert "본문" in out and "번째 줄" not in out
    assert "본문 3번째 줄" in askcard._hit_line({"where": "본문", "line": 3, "rule": "secret:x"})
    assert "<li>" in askcard._hit_line("글 하나")              # 사전이 아닌 항목도 지나간다
