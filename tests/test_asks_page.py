"""`/asks` 화면과 보내기(이슈 #20494 판 2 Task 7) — 관제소에서 팀원 요청 목록을 보고, 세션이 올린 초안을 사람이 보낸다.

목록은 팀 서버(`GET /asks?box=in|out`, `GET /asks/drafts`)를 읽고, 못 닿으면 사본(`team_ask`)으로 받은·보낸 것만 그린다. 보내기 폼은
받는 사람·볼 수 있는 사람·답 기한만 고치고(파일 날수와 글은 포털 링크), 사람이 누른 폼만 받는다 — 명령·세션 머리는 403, 서버에 못
닿으면 쌓지 않고 503 이다. 서버는 하위 프로세스로 띄운 시험 팀 서버(`team_server.ServerProc`)이고 콘솔은 alice(보내는 사람)다."""
import html.parser
import json
import re
import urllib.error
import urllib.parse
import urllib.request

import pytest

import askcopy
import asks_page
import askweb
import team_fixture
import teampull
import tracker
from team_server import ServerProc, console_site

ITEMS = [{"kind": "fact", "title": "users 표가 있나?"},
         {"kind": "person", "title": "옛 표를 지워도 되나?", "options": ["된다", "안 된다"]}]
WEB = {"kind": "web"}
_OPS = iter(range(1, 10_000))


def _op():
    return f"t7-op-{next(_OPS)}"


# ── 시험 팀 서버와 alice 의 콘솔 ───────────────────────────────────────────

@pytest.fixture
def srv(tmp_path, monkeypatch):
    s = ServerProc(tmp_path)
    console_site(tmp_path, monkeypatch, s, who="alice")
    monkeypatch.setattr(asks_page, "SENT_WAIT_S", 0)          # 사본이 오기를 기다리지 않는다 — 시험에는 동기화 스레드가 없다
    yield s
    s.close()


@pytest.fixture
def alice(srv):
    c = tracker.connect()
    team_fixture.joined(c, login="alice", epoch=srv.epoch)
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


def save_draft(srv, who="alice", **kw):
    """세션(요청 토큰 대신 같은 사람 토큰)이 초안을 올린다 → 초안."""
    body = {"to": "bob", "title": "DB 변경 네 문장 확인", "body": "select 1;\nselect 2;", "repo": "edge", "items": ITEMS, **kw}
    code, out = call(srv, who, "POST", "/asks/drafts", {"op_id": _op(), **body})
    assert code in (200, 201), out
    return out["draft"]


def send_ask(srv, who, to, title):
    d = save_draft(srv, who, to=to, title=title)
    code, out = call(srv, who, "POST", f"/asks/drafts/{d['id']}/send", {"op_id": _op(), "rev": d["rev"], "src": WEB})
    assert code == 201, out
    return out["ask"]["issue_id"]


def server_asks(srv, who="alice", box="out"):
    code, out = call(srv, who, "GET", f"/asks?box={box}")
    assert code == 200, out
    return out["asks"]


def server_draft(srv, did, who="alice"):
    return call(srv, who, "GET", f"/asks/drafts/{did}")


@pytest.fixture
def draft(srv, alice):
    return save_draft(srv)


@pytest.fixture
def handler(alice, monkeypatch):
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        yield c


class _Form(html.parser.HTMLParser):
    """보내기 폼의 칸 → 브라우저가 낼 값(숨은 칸·글 칸·고른 단추·고른 보기)."""

    def __init__(self):
        super().__init__()
        self.values, self._select, self._in_form = {}, None, False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form" and "/send" in (a.get("action") or ""):
            self._in_form = True
        if not self._in_form:
            return
        if tag == "input" and a.get("name"):
            kind = a.get("type", "text")
            if kind in ("radio", "checkbox") and "checked" not in a:
                return
            if kind in ("submit", "button"):
                return
            self.values.setdefault(a["name"], []).append(a.get("value") or "")
        elif tag == "select":
            self._select = a.get("name")
        elif tag == "option" and self._select and "selected" in a:
            self.values[self._select] = [a.get("value") or ""]

    def handle_endtag(self, tag):
        if tag == "select":
            self._select = None
        elif tag == "form":
            self._in_form = False


def form_of(page):
    p = _Form()
    p.feed(page)
    return p.values


def page_form(handler, did):
    code, page = handler.get(f"/asks/draft/{did}")
    assert code == 200, page
    return form_of(page)


def post(handler, path, form, headers=None, token="tok"):
    body = urllib.parse.urlencode({**form, "token": [token]}, doseq=True).encode()
    return handler.request("POST", path, {"Content-Type": "application/x-www-form-urlencoded", **(headers or {})}, body)


def alert_of(page):
    a = page[page.index('role="alert"'):]
    return a[:a.index("</div>")]


# ── 보내기 ─────────────────────────────────────────────────────────────────

def test_send_binds_the_waiting_issue(srv, alice, draft, handler):
    mine = tracker.create(alice, "DB 바꾸기", size="S")
    askcopy.wait_add(alice, issue_id=mine, draft_id=draft["id"])
    form = page_form(handler, draft["id"])
    assert form["rev"] == ["1"] and form["to"] == ["bob"]
    code, head, _ = post(handler, f"/asks/draft/{draft['id']}/send", form)
    assert code == 303, _
    sent = server_asks(srv)
    assert len(sent) == 1 and sent[0]["state"] == "waiting"
    ask_id = sent[0]["issue_id"]
    assert head["location"].endswith(f"/issues/{ask_id}#ask-card")
    assert alice.execute("SELECT ask_id FROM ask_wait WHERE draft_id=?", (draft["id"],)).fetchone()[0] == ask_id
    assert server_draft(srv, draft["id"])[0] == 404               # 보낸 초안은 서버에서 걷힌다


def test_send_from_a_session_is_403(srv, draft, handler):
    form = page_form(handler, draft["id"])
    form["due_at"] = ["2027-01-05T17:00"]                          # 칸을 고친 폼이어도 저장조차 안 한다
    for hdr in ({"X-Watchdog-Src": "cli:team-ask"}, {"X-Watchdog-Session": "ab12cd34"}):
        assert post(handler, f"/asks/draft/{draft['id']}/send", form, hdr)[0] == 403
    assert post(handler, f"/asks/draft/{draft['id']}/send", form, token="wrong")[0] == 403
    code, out = server_draft(srv, draft["id"])
    assert code == 200 and out["draft"]["rev"] == 1 and out["draft"]["body"]["due_at"] == ""
    assert server_asks(srv) == []


def test_session_src_refused_without_calling_the_server(srv, draft, monkeypatch):
    calls = []
    monkeypatch.setattr(askweb, "_write", lambda *a, **k: calls.append(a) or (201, {}))
    for src in (("cli", "team-ask", ""), ("web", "POST /asks/draft/1/send", "ab12cd34")):
        code, _body, loc = asks_page.handle_send(draft["id"], {"rev": ["1"], "op": ["pcA0001-rf-aaaaaaaaaaaa"]}, src)
        assert (code, loc) == (403, None)
    assert calls == []


def test_server_down_refuses(srv, alice, draft, handler):
    form = page_form(handler, draft["id"])
    form["due_at"] = ["2027-01-05T17:00"]
    srv.stop()
    code, _h, page = post(handler, f"/asks/draft/{draft['id']}/send", form)
    assert code == 503 and "팀 서버에 닿지 않아" in page
    assert 'value="2027-01-05T17:00"' in page                       # 친 값은 그대로
    assert f'value="{form["op"][0]}"' in page                       # 나갔는지 모르니 같은 op_id 로 다시 누른다
    assert alice.execute("SELECT COUNT(*) FROM sync_outbox").fetchone()[0] == 0
    srv.start()
    assert server_asks(srv) == []                                   # 서버를 켠 뒤에도 요청이 0개
    code, out = server_draft(srv, draft["id"])
    assert code == 200 and out["draft"]["rev"] == 1


def test_changed_draft_shows_both(srv, draft, handler):
    form = page_form(handler, draft["id"])                          # rev 1 로 읽은 화면
    code, out = call(srv, "alice", "POST", "/asks/drafts",
                     {"op_id": _op(), "draft_id": draft["id"], "rev": 1, "title": "DB 변경 다섯 문장 확인"})
    assert code == 200 and out["draft"]["rev"] == 2                 # 그사이 세션이 초안을 고쳤다
    form["due_at"] = ["2027-01-05T17:00"]
    code, _h, page = post(handler, f"/asks/draft/{draft['id']}/send", form)
    assert code == 409
    assert 'value="2027-01-05T17:00"' in page                       # 친 값이 남고
    assert "DB 변경 다섯 문장 확인" in page and "새로 온 초안" in page   # 새 초안이 나란히 선다
    assert form_of(page)["rev"] == ["2"]
    assert server_asks(srv) == []
    code, _h, _p = post(handler, f"/asks/draft/{draft['id']}/send", form_of(page))
    assert code == 303 and server_asks(srv)[0]["due_at"].startswith("2027-01-05T17:00")


def test_secret_hit_shows_where_not_value(srv, draft, handler, monkeypatch):
    value = "s3cr3t-" + "Q" * 12
    call(srv, "alice", "POST", "/asks/drafts", {"op_id": _op(), "draft_id": draft["id"], "rev": 1, "body": f"select 1;\n비번 {value}"})
    monkeypatch.setattr(askweb, "_rules", lambda: [("pc-secret", re.compile(re.escape(value)))])
    form = page_form(handler, draft["id"])
    code, _h, page = post(handler, f"/asks/draft/{draft['id']}/send", form)
    assert code == 422
    alert = alert_of(page)
    assert value not in alert and "본문" in alert and "2번째 줄" in alert
    assert "비밀값이 아니다" in page and 'name="local_ok"' in page
    assert server_asks(srv) == []
    form = form_of(page)
    form["local_ok"] = [re.search(r'name="local_ok" value="([^"]+)"', page).group(1)]
    code, _h, _p = post(handler, f"/asks/draft/{draft['id']}/send", form)
    assert code == 303 and len(server_asks(srv)) == 1               # 사람이 넘긴 글은 나간다(서버 패턴에는 안 걸린다)


def test_server_secret_refusal_carries_only_the_server_allow(srv, draft, handler, monkeypatch):
    token = "ghp" + "_" + "Ab3" * 10                                # 서버 패턴(GitHub 토큰)에 걸리는 글 — 조각을 이어 짓는다(커밋 마스킹)
    monkeypatch.setattr(askweb, "_rules", lambda: [])               # 이 PC 훑기는 지나게 해 서버 거절만 잰다
    call(srv, "alice", "POST", "/asks/drafts", {"op_id": _op(), "draft_id": draft["id"], "rev": 1, "body": f"토큰 {token}"})
    form = page_form(handler, draft["id"])
    form["allow"] = ["forged"]                                     # 폼이 지어 낸 allow 는 실리지 않는다
    code, _h, page = post(handler, f"/asks/draft/{draft['id']}/send", form)
    assert code == 422 and token not in alert_of(page) and 'name="allow_do"' in page
    assert server_asks(srv) == []
    form = form_of(page)
    form["allow_do"] = ["send"]
    code, _h, _p = post(handler, f"/asks/draft/{draft['id']}/send", form)
    assert code == 303 and len(server_asks(srv)) == 1


def test_double_submit_is_one_ask(srv, draft, handler):
    form = page_form(handler, draft["id"])
    form["due_at"] = ["2027-01-05T17:00"]                          # 저장과 보내기를 둘 다 지나는 폼
    first = post(handler, f"/asks/draft/{draft['id']}/send", form)
    again = post(handler, f"/asks/draft/{draft['id']}/send", form)  # 응답이 끊겨 다시 누른 같은 폼
    assert first[0] == again[0] == 303 and first[1]["location"] == again[1]["location"]
    assert len(server_asks(srv)) == 1


# ── 목록 ───────────────────────────────────────────────────────────────────

def test_list_puts_my_turn_first(srv, alice, draft, handler):
    send_ask(srv, "alice", "bob", "내가 보낸 물음")                  # 답을 기다린다 — 내 차례가 아니다
    send_ask(srv, "bob", "alice", "bob 이 보낸 물음")                 # 내가 답할 차례
    code, page = handler.get("/asks")
    assert code == 200
    assert page.index("bob 이 보낸 물음") < page.index("내가 보낸 물음")
    assert page.index("내 차례") < page.index("bob 이 보낸 물음")
    assert f"/asks/draft/{draft['id']}" in page and "보내기 전" in page
    teampull.pull_once(alice)
    srv.stop()
    code, page = handler.get("/asks")
    assert code == 200 and "bob 이 보낸 물음" in page and "내가 보낸 물음" in page
    assert page.index("bob 이 보낸 물음") < page.index("내가 보낸 물음")
    assert "팀 서버에 닿지 않아" in page and f"/asks/draft/{draft['id']}" not in page


def test_list_on_a_console_that_has_not_joined(tmp_path, monkeypatch):
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        code, page = c.get("/asks")
    assert code == 200 and "팀 서버" in page


def test_days_are_read_only_with_a_portal_link(srv, draft, handler):
    req = urllib.request.Request(
        srv.url + f"/api/v1/asks/drafts/{draft['id']}/files?" + urllib.parse.urlencode({"op_id": _op(), "name": "plan.sql", "days": "30"}),
        method="POST", data=b"select 1;\n",
        headers={"Authorization": f"Bearer {srv.tokens['alice']}", "Content-Type": "application/octet-stream", "X-Watchdog-Epoch": srv.epoch})
    with urllib.request.urlopen(req, timeout=5) as r:
        assert r.status == 201
    code, page = handler.get(f"/asks/draft/{draft['id']}")
    assert code == 200
    assert "plan.sql" in page and "30일 동안" in page
    assert 'name="days-' not in page and 'name="title"' not in page and 'name="body"' not in page
    assert f"{srv.url}/ask/draft/{draft['id']}" in page and "포털에서 고치기" in page
    assert 'name="to"' in page and 'name="visible"' in page and 'name="due_at"' in page
    assert 'name="rev" value="2"' in page and 'name="op"' in page


def test_sender_card_carries_the_discord_line(srv, alice, handler):
    iid = send_ask(srv, "alice", "bob", "DB 변경 네 문장 확인")
    teampull.pull_once(alice)
    code, card = handler.get(f"/issues/{iid}/ask-card?back=")
    assert code == 200
    line = f"[팀원 요청 #{iid}] DB 변경 네 문장 확인 · 물음 2개 {srv.url}/ask/{iid}"
    assert line in card and "복사" in card


# ── 최종 리뷰 I-1 — 안 나간 요청을 「보냈다」·「없는 초안」으로 말하지 않는다 ──────────────

def test_saved_then_send_down_then_edit_again_is_a_normal_send(srv, draft, handler, monkeypatch):
    """저장은 됐고 보내기만 못 닿은 뒤(503) 칸을 다시 고쳐 누르면, 저장 op 가 새로 나가 저장·보내기가 정상으로 된다 —
    옛 꼴(`<op>-s` 고정)은 같은 op·다른 본문이라 서버가 409 `op_conflict` 로 답해 「이미 한 번 보냈다」를 띄웠다."""
    form = page_form(handler, draft["id"])
    form["due_at"] = ["2027-01-05T17:00"]
    real_send = askweb.send

    def down(*a, **k):
        raise askweb.Unreachable("시험 — 보내기만 못 닿는다", 0)
    monkeypatch.setattr(askweb, "send", down)
    code, _h, page = post(handler, f"/asks/draft/{draft['id']}/send", form)
    assert code == 503 and "팀 서버에 닿지 않아" in page
    assert server_draft(srv, draft["id"])[1]["draft"]["rev"] == 2          # 저장은 됐다
    again = form_of(page)
    assert again["op"] == form["op"]                                        # 보내기 op 는 그대로(멱등)
    again["due_at"] = ["2027-01-06T09:00"]                                  # 칸을 또 고친다
    monkeypatch.setattr(askweb, "send", real_send)
    code, _h, page = post(handler, f"/asks/draft/{draft['id']}/send", again)
    assert code == 303, alert_of(page) if 'role="alert"' in page else page
    sent = server_asks(srv)
    assert len(sent) == 1 and sent[0]["due_at"].startswith("2027-01-06T09:00")


@pytest.mark.parametrize("code,want,status", [(404, asks_page.DRAFT_GONE, 404), (500, "팀 서버에 닿지 않는다", 503),
                                              (0, "팀 서버에 닿지 않는다", 503), (401, "팀 서버가 거절했다(401)", 502),
                                              (426, "팀 서버가 거절했다(426)", 502)])
def test_render_draft_says_what_the_server_said(srv, alice, monkeypatch, code, want, status):
    """`/asks/draft/<n>` 은 서버 404 만 「없는 초안」이다. 5xx 와 못 닿음은 503, 그 밖의 거절은 코드째 말한다."""
    def fake(conn, did):
        if code == 0:
            raise askweb.Unreachable("시험", 0)
        return code, {"error": "x"}
    monkeypatch.setattr(askweb, "draft", fake)
    got, page = asks_page.render_draft("tok", 7)
    assert got == status and want in page
    if code != 404:
        assert asks_page.DRAFT_GONE not in page
