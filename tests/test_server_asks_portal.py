"""팀원 요청(이슈 #20494 판 1 Task 4) — 포털 화면. 관제소도 에이전트도 없이 브라우저만으로 읽고 답하는 길을 잰다.

시험은 화면이 그린 폼을 그대로 읽어(`Form`) 브라우저처럼 보낸다 — 폼에 빠진 칸이 있으면 시험도 진다. 사람은 alice(물은 사람),
bob(받은 사람), carol(나머지)이고 서버는 루프백 빈 포트다."""
import datetime
import http.client
import json
import re
import threading
import urllib.parse
from html.parser import HTMLParser

import pytest

import tracker

from server import askfile, asks, asks_api, asks_portal, db, journal, people_srv, portal, webauth
from server.app import ApiError
from server_ask_fixture import make_ask, run      # noqa: F401

SECRET = "ghp" + "_" + "Ab3" * 10                 # 조각을 이어 짓는다 — 커밋 마스킹과 발행 게이트가 이 파일을 안 건드리게
SECRET2 = "ghp" + "_" + "Zz9" * 10
ITEMS = [{"kind": "fact", "title": "표가 있나?", "options": []}, {"kind": "person", "title": "지워도 되나?", "options": ["된다", "안 된다"]},
         {"kind": "fact", "title": "행 수는?", "options": []}]
XSS = "<script>alert(1)</script>"
TABLES = ("issue", "issue_decision", "issue_log", "team_change", "ask", "ask_file", "ask_draft", "op_seen")


class Form(HTMLParser):
    """화면의 `#ask-form` 을 브라우저가 보낼 꼴로 읽는다 — `fields`(이름, 값 짝)와 `buttons`(보이는 글: (이름, 값, formaction))."""

    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.fields, self.buttons, self.action = [], {}, None
        self._in = self._text = self._sel = self._btn = None
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self._in = a.get("id") == "ask-form"
            if self._in:
                self.action = a["action"]
        if not self._in:
            return
        kind = a.get("type", "text")
        if tag == "input" and a.get("name") and kind != "file" and (kind not in ("radio", "checkbox") or "checked" in a):
            self.fields.append((a["name"], a.get("value", "")))
        elif tag == "textarea" and a.get("name"):
            self._text = [a["name"], ""]
        elif tag == "select":
            self._sel = [a["name"], None]
        elif tag == "option" and self._sel and (self._sel[1] is None or "selected" in a):
            self._sel[1] = a["value"]
        elif tag == "button":
            self._btn = [a.get("name"), a.get("value"), a.get("formaction"), ""]

    def handle_data(self, data):
        if self._text:
            self._text[1] += data
        if self._btn:
            self._btn[3] += data

    def handle_endtag(self, tag):
        if tag == "form":
            self._in = False
        elif tag == "textarea" and self._text:
            self.fields.append((self._text[0], self._text[1].removeprefix("\n")))
            self._text = None
        elif tag == "select" and self._sel:
            self.fields.append((self._sel[0], self._sel[1] or ""))
            self._sel = None
        elif tag == "button" and self._btn:
            self.buttons.setdefault(self._btn[3].strip(), tuple(self._btn[:3]))
            self._btn = None

    def get(self, name):
        return next((v for k, v in self.fields if k == name), None)

    def all(self, name):
        return [v for k, v in self.fields if k == name]

    def body(self, button, **change):
        """그 단추를 눌렀을 때의 본문. `change` 는 사람이 고친 칸이고 이름의 `_` 는 `-` 로 읽는다(`a_1` → `a-1`), None 은 뺀다, 목록은 여러 값."""
        change = {re.sub(r"_(\d+)$", r"-\1", k): v for k, v in change.items()}
        pairs = [(k, v) for k, v in self.fields if k not in change]
        for k, v in change.items():
            pairs += [(k, x) for x in (v if isinstance(v, list) else [v]) if x is not None]
        name, value, action = self.buttons[button]
        return urllib.parse.urlencode(pairs + [(name, value)]).replace("%0A", "%0D%0A"), action or self.action


class Who:
    """로그인한 브라우저 하나."""

    def __init__(self, run, login):
        self.port = run.srv.server_address[1]
        with db.tx(run.conn):
            cookie, self.csrf = webauth.login_start(run.conn, run.user_id(login), ip="127.0.0.1", ua="t")
        self.cookie = f"{webauth.COOKIE}={cookie}"

    def req(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            h = {"Cookie": self.cookie, **(headers or {})}
            if body is not None:
                h.setdefault("Content-Type", "application/x-www-form-urlencoded")
            c.request(method, path, body=body, headers=h)
            r = c.getresponse()
            return r.status, r, r.read().decode("utf-8", "replace")
        finally:
            c.close()

    def get(self, path):
        return self.req("GET", path)

    def form(self, path):
        code, _, text = self.get(path)
        assert code == 200, text
        return Form(text)

    def press(self, form, button, **change):
        body, action = form.body(button, **change)
        return self.req("POST", action, body)

    def upload(self, did, name, data, *, op="up1", days=7, csrf=None):
        q = urllib.parse.urlencode({"op_id": op, "name": name, "days": days})
        return self.req("POST", f"/ask/draft/{did}/file?{q}", data,
                        {"Content-Type": "application/octet-stream", "X-CSRF-Token": self.csrf if csrf is None else csrf})


@pytest.fixture
def who(run):
    return {n: Who(run, n) for n in ("alice", "bob", "carol")}


def counts(run):
    return {t: run.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}


def draft(run, login="alice", by="agent", **body):
    """다 채운 요청 초안 → 번호."""
    body = {"to": "bob", "title": "DB 확인 요청", "body": "select 1;", "repo": "edge", "items": ITEMS, **body}
    with db.tx(run.conn):
        return asks.draft_save(run.conn, run.user_id(login), "request", body, by=by)["id"]


def sent(run, who, **body):
    """alice 가 화면에서 보낸 요청 → 번호."""
    did = draft(run, **body)
    code, r, text = who["alice"].press(who["alice"].form(f"/ask/draft/{did}"), "Bob에게 보내기")
    assert code == 303, text
    return int(r.getheader("Location").rsplit("/", 1)[1])


def answer_draft(run, iid, rows, by="agent", rev=None):
    with db.tx(run.conn):
        return asks.draft_save(run.conn, run.user_id("bob"), "answer", {"answers": rows}, by=by, issue_id=iid, rev=rev)


def view(run, iid):
    return asks.view(run.conn, iid)


ANSWERS = {"a_1": "있다", "o_2": "1", "a_3": "12"}


# ── 문 ────────────────────────────────────────────────────────────────

def test_stranger_goes_to_login_and_comes_back(run, who):
    iid = sent(run, who)
    anon = Who(run, "bob")
    anon.cookie = ""
    for path in ("/asks", f"/ask/{iid}", "/ask/draft/1", f"/ask/{iid}/file/1"):
        code, r, _ = anon.get(path)
        assert (code, r.getheader("Location")) == (302, "/login?next=" + urllib.parse.quote(path, safe="")), path
        assert webauth.safe_next(path) == path


def test_member_uses_asks_and_header_counts_my_turn(run, who):
    people_srv.set_admin(run.conn, run.user_id("alice"), True)
    sent(run, who)
    code, _, text = who["bob"].get("/asks")
    assert code == 200 and 'href="/asks"' in text and 'href="/people"' not in text
    assert re.search(r'href="/asks"[^>]*>팀원 요청 <b class="cnt"[^>]*>1</b>', text)
    assert 'class="cnt"' not in who["alice"].get("/asks")[2]


def test_other_issue_hidden_ask_and_unknown_number_are_the_same_404(run, who):
    hidden = make_ask(run, visible="pair", title="숨은 제목")
    issue = run.api.new_issue("보통 이슈")
    seen = []
    for path in (f"/ask/{hidden}", f"/ask/{issue}", "/ask/999999", "/ask/99999999999999999999", "/ask/abc",
                 f"/ask/{hidden}/file/1", "/ask/999999/file/1"):
        code, _, text = who["carol"].get(path)
        seen.append((code, text.replace(path, "")))
    assert {c for c, _ in seen} == {404} and len({t for _, t in seen}) == 1
    body = urllib.parse.urlencode({"token": who["carol"].csrf, "do": "close", "op_id": "x1"})
    posts = [who["carol"].req("POST", f"/ask/{i}", body) for i in (hidden, issue, 999999)]
    assert {p[0] for p in posts} == {404} and len({p[2] for p in posts}) == 1
    assert "숨은 제목" not in posts[0][2]


def test_post_without_csrf_is_403_and_writes_nothing(run, who):
    iid, did = sent(run, who), draft(run)
    run.conn.execute("INSERT INTO ask_file(owner_id, draft_id, name, sha256, bytes, days, expires) VALUES (?, ?, 'a', 'x', 1, 7, 0)",
                     (run.user_id("alice"), did))
    run.conn.commit()
    before = counts(run)
    form = urllib.parse.urlencode({"do": "save", "op_id": "x", "rev": "1", "token": "", "title": "바뀐 제목"})
    for path in ("/asks/new", f"/ask/draft/{did}", f"/ask/draft/{did}/file/1", f"/ask/{iid}", f"/ask/{iid}/file/1"):
        assert who["alice"].req("POST", path, form)[0] == 403, path
    for bad in ("", "아님", who["bob"].csrf):
        assert who["alice"].upload(did, "a.txt", b"x", csrf=bad.encode("utf-8").decode("latin-1"))[0] == 403
    assert counts(run) == before and not askfile.draft_files(run.conn, did)[1:]


def test_lost_login_still_shows_what_was_typed(run, who):
    iid = sent(run, who)
    form = who["bob"].form(f"/ask/{iid}")
    who["bob"].cookie = ""
    code, _, text = who["bob"].press(form, "답 보내기", a_1="길게 쓴 답")
    assert code == 403 and "길게 쓴 답" in text and f"/login?next=%2Fask%2F{iid}" in text


def test_lost_login_also_shows_the_options_typed(run, who):
    """물음 칸의 보기(`p-N`)도 건져 보이는 카드에 든다."""
    did = draft(run)
    form = who["alice"].form(f"/ask/draft/{did}")
    who["alice"].cookie = ""
    code, _, text = who["alice"].press(form, "저장", p_1="가나다 보기\n라마바 보기")
    assert code == 403 and "가나다 보기" in text and "라마바 보기" in text and "물음 1 의 보기" in text


# ── 목록 ──────────────────────────────────────────────────────────────

def test_list_puts_my_turn_first_with_count_and_due(run, who):
    mine = sent(run, who, title="밥이 할 일", due_at="2031-02-03T17:00")
    with db.tx(run.conn):
        other = asks.draft_save(run.conn, run.user_id("bob"), "request",
                                {"to": "carol", "title": "캐롤 기다림", "repo": "edge", "items": ITEMS[:1]}, by="person")["id"]
    assert who["bob"].press(who["bob"].form(f"/ask/draft/{other}"), "Carol에게 보내기")[0] == 303
    draft(run, "bob", title="아직 안 보낸 것")
    text = who["bob"].get("/asks")[2]
    assert f'href="/ask/{mine}"' in text and "물음 3개" in text and "2031-02-03 17:00까지" in text
    assert text.index("내 차례") < text.index("밥이 할 일") < text.index("아직 안 보낸 것") < text.index("캐롤 기다림")


def test_overdue_is_what_the_server_says(run, who):
    """「기한 지남」은 서버의 `overdue` 대로다 — 답을 기다릴 때만이고, 되물어 공이 물은 사람에게 있으면 기한만 보인다."""
    iid = sent(run, who, due_at="2031-02-03T17:00")
    with db.tx(run.conn):
        run.conn.execute("UPDATE ask SET due_at='2020-02-03T17:00' WHERE issue_id=?", (iid,))
    for path in ("/asks", f"/ask/{iid}"):
        assert "기한 지남(2020-02-03 17:00)" in who["bob"].get(path)[2], path
    assert who["bob"].press(who["bob"].form(f"/ask/{iid}"), "되묻기", text_ask_back="무엇?")[0] == 303
    for path in ("/asks", f"/ask/{iid}"):
        text = who["alice"].get(path)[2]
        assert "기한 지남" not in text and "2020-02-03 17:00까지" in text, path


def test_new_makes_one_empty_draft_even_when_pressed_twice(run, who):
    m = re.search(r'name="op_id" value="([^"]+)"', who["alice"].get("/asks")[2])
    body = urllib.parse.urlencode({"token": who["alice"].csrf, "op_id": m[1]})
    got = [who["alice"].req("POST", "/asks/new", body) for _ in range(2)]
    assert [g[0] for g in got] == [303, 303] and got[0][1].getheader("Location") == got[1][1].getheader("Location")
    rows = asks.draft_list(run.conn, run.user_id("alice"))
    assert len(rows) == 1 and rows[0]["by"] == "person" and got[0][1].getheader("Location") == f"/ask/draft/{rows[0]['id']}"


# ── 보내기 전 ─────────────────────────────────────────────────────────

def test_write_by_hand_add_a_question_and_send(run, who):
    with db.tx(run.conn):
        did = asks.draft_save(run.conn, run.user_id("alice"), "request", {}, by="person")["id"]
    a, path = who["alice"], f"/ask/draft/{did}"
    f = a.form(path)
    assert f.get("t-1") == "" and f.get("t-2") is None and f.get("k-1") == "person"
    code, r, _ = a.press(f, "물음 더하기", to="bob", title="손으로 쓴 요청", repo="edge", k_1="person", t_1="되나?", p_1="된다\n\n안 된다")
    assert (code, r.getheader("Location")) == (303, path)
    f = a.form(path)
    assert (f.get("t-1"), f.get("p-1"), f.get("t-2")) == ("되나?", "된다\n안 된다", "")
    assert f.get("title") == "손으로 쓴 요청"
    code, r, text = a.press(f, "Bob에게 보내기", body="줄1\n줄2")
    assert code == 303, text
    ask = view(run, int(r.getheader("Location").rsplit("/", 1)[1]))
    assert ask["body"] == "줄1\n줄2" and [(q["kind"], q["title"], q["options"]) for q in ask["questions"]] == [("person", "되나?", ["된다", "안 된다"])]


def test_same_send_twice_is_one_ask_and_the_same_page(run, who):
    a = who["alice"]
    f = a.form(f"/ask/draft/{draft(run)}")
    got = [a.press(f, "Bob에게 보내기", title="고친 제목") for _ in range(2)]
    assert [g[0] for g in got] == [303, 303] and got[0][1].getheader("Location") == got[1][1].getheader("Location")
    assert run.conn.execute("SELECT COUNT(*) FROM ask").fetchone()[0] == 1
    assert view(run, int(got[0][1].getheader("Location").rsplit("/", 1)[1]))["title"] == "고친 제목"


def test_send_pressed_twice_at_once_lands_both_on_the_ask(run, who):
    a = who["alice"]
    f = a.form(f"/ask/draft/{draft(run)}")
    out, gate = [], threading.Barrier(4)

    def go():
        gate.wait()
        out.append(a.press(f, "Bob에게 보내기", title="고친 제목"))
    ts = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert {o[0] for o in out} == {303} and len({o[1].getheader("Location") for o in out}) == 1
    assert run.conn.execute("SELECT COUNT(*) FROM ask").fetchone()[0] == 1


def test_after_send_the_page_shows_the_discord_line_and_copy(run, who, monkeypatch):
    monkeypatch.setenv("WATCHDOG_OPS", "https://team.example/watchdog")
    iid = sent(run, who, title="DB 변경\n네 문장 확인", due_at="2031-12-18T17:00")
    text = who["alice"].get(f"/ask/{iid}")[2]
    assert f"[팀원 요청 #{iid}] DB 변경 네 문장 확인 · 물음 3개 · 12-18 17:00까지 https://team.example/watchdog/ask/{iid}" in text
    assert ">복사</button>" in text and "navigator.clipboard" in text
    assert "팀원 요청 #" in who["bob"].get(f"/ask/{iid}")[2] and "복사" not in who["bob"].get(f"/ask/{iid}")[2]


def test_discord_line_words():
    now = datetime.datetime(2026, 12, 17, 9, 0)
    ask = {"issue_id": 2520, "title": "DB 변경 네 문장 확인", "due_at": "2026-12-17T17:00:00",
           "items": [{"seq": 1, "round": 1}, {"seq": 2, "round": 1}, {"seq": 3, "round": 1}]}
    assert asks_portal.discord_line(ask, "L", now=now) == "[팀원 요청 #2520] DB 변경 네 문장 확인 · 물음 3개 · 17:00까지 L"
    assert asks_portal.discord_line({**ask, "due_at": "2026-12-18T17:00:00"}, "L", now=now).endswith(" · 물음 3개 · 12-18 17:00까지 L")
    assert asks_portal.discord_line({**ask, "due_at": ""}, "L", now=now) == "[팀원 요청 #2520] DB 변경 네 문장 확인 · 물음 3개 L"
    assert asks_portal.discord_answer({**ask, "items": ask["items"] + [{"seq": 4, "round": 2}]}, "L") == "[팀원 요청 #2520] 답 1개 보냄 L"


def test_incomplete_names_the_empty_fields_and_keeps_the_text(run, who):
    a = who["alice"]
    f = a.form(f"/ask/draft/{draft(run)}")
    code, _, text = a.press(f, "Bob에게 보내기", title="", t_2="", body="친 글")
    g = Form(text)
    assert code == 422 and "제목" in text and "물음 2" in text
    assert g.get("body") == "친 글" and g.get("p-2") == "된다\n안 된다" and g.get("op_id") != f.get("op_id")
    assert a.press(g, "Bob에게 보내기", title="채운 제목", t_2="채운 물음")[0] == 303


def test_changed_recipient_is_confirmed_by_name_before_it_goes(run, who):
    """단추의 이름과 고른 사람이 다르면(스크립트가 꺼진 브라우저) 이름이 맞는 단추를 다시 누르게 한다."""
    a = who["alice"]
    f = a.form(f"/ask/draft/{draft(run)}")
    code, _, text = a.press(f, "Bob에게 보내기", to="carol")
    assert code == 409 and "Carol에게 보내기" in text and counts(run)["ask"] == 0
    assert a.press(Form(text), "Carol에게 보내기")[0] == 303


def test_unknown_person_lists_people_and_stays(run, who):
    a = who["alice"]
    f = a.form(f"/ask/draft/{draft(run, to='ghost')}")
    code, _, text = a.press(f, "ghost에게 보내기")
    assert code == 422 and "Bob" in text and "Carol" in text and "ghost" in text
    assert a.press(Form(text), "ghost에게 보내기", to="bob", named="bob")[0] == 303


def test_secret_shows_place_not_value_and_not_a_secret_sends(run, who):
    a = who["alice"]
    did = draft(run, body=f"첫 줄\n토큰 {SECRET}")
    code, _, text = a.press(a.form(f"/ask/draft/{did}"), "Bob에게 보내기")
    assert code == 422 and '<a href="#f-body">근거</a> 2번째 줄' in text and "비밀값이 아니다" in text
    assert SECRET not in re.sub(r"<textarea.*?</textarea>", "", text, flags=re.S)      # 값은 사람이 쓰던 칸에만 있다
    assert counts(run)["ask"] == 0
    assert a.press(Form(text), "비밀값이 아니다")[0] == 303


def test_not_a_secret_is_dropped_once_anything_is_edited(run, who):
    a = who["alice"]
    did = draft(run, body=SECRET)
    text = a.press(a.form(f"/ask/draft/{did}"), "Bob에게 보내기")[2]
    for change in ({"title": "바뀐 제목"}, {"body": SECRET2}):
        code, _, again = a.press(Form(text), "비밀값이 아니다", **change)
        assert code == 422 and "비밀값이 아니다" in again and counts(run)["ask"] == 0
        text = again
    assert a.press(Form(text), "비밀값이 아니다")[0] == 303


def test_no_scrub_rules_keeps_the_text(run, who, monkeypatch):
    from server import asksecret
    iid = sent(run, who)
    monkeypatch.setattr(asksecret.pubgate, "scrub_module", lambda: (_ for _ in ()).throw(OSError("x")))
    code, _, text = who["bob"].press(who["bob"].form(f"/ask/{iid}"), "답 보내기", **ANSWERS)
    g = Form(text)
    assert code == 503 and "관리하는 사람" in text and (g.get("a-1"), g.get("o-2")) == ("있다", "1")


@pytest.mark.parametrize("error", [db.DbBusy, db.IoError])
def test_typed_text_survives_when_the_server_cannot_read_back(run, who, monkeypatch, error):
    """거절 뒤에 화면을 다시 그리려고 읽는 것까지 실패해도 친 글은 남는다."""
    a, b, did, iid = who["alice"], who["bob"], draft(run), sent(run, who)
    fa, fb = a.form(f"/ask/draft/{did}"), b.form(f"/ask/{iid}")

    def fail(*_a, **_k):
        raise error("x")
    monkeypatch.setattr(asks, "draft_save", fail)
    monkeypatch.setattr(asks, "draft_get", fail)
    code, _, text = a.press(fa, "Bob에게 보내기", body="사라지면 안 되는 근거")
    assert code in (500, 503) and "사라지면 안 되는 근거" in text
    real, calls = asks.view, []

    def second(*args):
        calls.append(1)
        return real(*args) if len(calls) == 1 else fail()
    monkeypatch.setattr(asks, "view", second)
    code, _, text = b.press(fb, "저장", a_1="사라지면 안 되는 답")
    assert code in (500, 503) and "사라지면 안 되는 답" in text and len(calls) > 1


def test_rev_conflict_on_request_keeps_typed_text_and_shows_new_draft(run, who):
    a, did = who["alice"], draft(run)
    f = a.form(f"/ask/draft/{did}")
    with db.tx(run.conn):
        asks.draft_save(run.conn, run.user_id("alice"), "request", {"body": "에이전트가 새로 쓴 근거"}, by="agent", draft_id=did, rev=1)
    code, _, text = a.press(f, "Bob에게 보내기", body="사람이 친 근거")
    g = Form(text)
    assert code == 409 and g.get("body") == "사람이 친 근거" and "에이전트가 새로 쓴 근거" in text and counts(run)["ask"] == 0
    assert asks.draft_get(run.conn, run.user_id("alice"), did)["body"]["body"] == "에이전트가 새로 쓴 근거"
    code, r, text = a.press(g, "Bob에게 보내기")
    assert code == 303, text
    assert view(run, int(r.getheader("Location").rsplit("/", 1)[1]))["body"] == "사람이 친 근거"


def test_too_long_text_is_refused_and_kept(run, who):
    a = who["alice"]
    big = "가" * 400_000
    code, _, text = a.press(a.form(f"/ask/draft/{draft(run)}"), "저장", body=big)
    assert code == 413 and Form(text).get("body") == big


def test_drop_draft_then_press_send_shows_the_text(run, who):
    a, did = who["alice"], draft(run)
    f = a.form(f"/ask/draft/{did}")
    assert a.press(f, "초안 버리기")[1].getheader("Location") == "/asks"
    assert a.press(f, "초안 버리기")[0] == 303              # 두 번 눌러도 같은 곳
    code, _, text = a.press(f, "Bob에게 보내기", body="사라지면 안 되는 글")
    assert code == 404 and "사라지면 안 되는 글" in text


def test_draft_is_only_for_its_owner(run, who):
    did = draft(run)
    body = urllib.parse.urlencode({"token": who["bob"].csrf, "do": "save", "op_id": "x", "rev": "1", "title": "뺏기"})
    assert who["bob"].get(f"/ask/draft/{did}")[0] == 404 and who["bob"].req("POST", f"/ask/draft/{did}", body)[0] == 404
    assert "DB 확인 요청" not in who["bob"].get("/asks")[2]
    assert asks.draft_get(run.conn, run.user_id("alice"), did)["rev"] == 1


# ── 파일 ──────────────────────────────────────────────────────────────

def test_upload_days_remove_and_send(run, who):
    a, did = who["alice"], draft(run)
    f = a.form(f"/ask/draft/{did}")
    code, _, text = a.upload(did, f"{XSS}.txt", "글".encode(), op=f.get("op_id") + "-f1")
    out = json.loads(text)
    assert code == 201 and out["rev"] == 2 and XSS not in out["files"] and "&lt;script&gt;" in out["files"]
    assert json.loads(a.upload(did, f"{XSS}.txt", "글".encode(), op=f.get("op_id") + "-f1")[2])["rev"] == 2      # 끊긴 뒤 다시
    a.upload(did, "b.txt", b"b", op="other")
    f = a.form(f"/ask/draft/{did}")
    one, two = asks.draft_get(run.conn, run.user_id("alice"), did)["files"]
    assert f.get(f"days-{one['id']}") == "7"
    gone = f.body("저장", title="친 제목", **{f"days-{one['id']}": "30"})[0].replace("do=save", "do=drop")
    code, r, _ = a.req("POST", f"/ask/draft/{did}/file/{two['id']}", gone)
    assert (code, r.getheader("Location")) == (303, f"/ask/draft/{did}")
    d = asks.draft_get(run.conn, run.user_id("alice"), did)
    assert [(x["id"], x["days"]) for x in d["files"]] == [(one["id"], 30)] and d["body"]["title"] == "친 제목"
    assert a.get(f"/ask/draft/{did}/file/{one['id']}")[2] == "글"
    code, r, _ = a.press(a.form(f"/ask/draft/{did}"), "Bob에게 보내기")
    iid = int(r.getheader("Location").rsplit("/", 1)[1])
    text = who["bob"].get(f"/ask/{iid}")[2]
    assert "30일 남음" in text and XSS not in text and who["bob"].get(f"/ask/{iid}/file/{one['id']}")[2] == "글"


@pytest.mark.parametrize("days,size,code", ((3, 1, 400), (7, 0, 400)))
def test_bad_upload_is_json_with_a_message(run, who, days, size, code):
    got = who["alice"].upload(draft(run), "a.txt", b"x" * size, days=days)
    assert got[0] == code and json.loads(got[2])["message"]
    assert counts(run)["ask_file"] == 0


def test_upload_to_someone_elses_draft_is_404(run, who):
    assert who["bob"].upload(draft(run), "a.txt", b"x")[0] == 404 and counts(run)["ask_file"] == 0


def test_sender_turns_a_file_off_and_the_link_says_expired(run, who):
    did = draft(run)
    who["alice"].upload(did, "a.txt", b"hi")
    iid = int(who["alice"].press(who["alice"].form(f"/ask/draft/{did}"), "Bob에게 보내기")[1].getheader("Location").rsplit("/", 1)[1])
    fid = view(run, iid)["files"][0]["id"]
    assert "파일 끄기" not in Form(who["bob"].get(f"/ask/{iid}")[2]).buttons
    body = urllib.parse.urlencode({"token": who["bob"].csrf, "op_id": "b1", "do": "off"})
    assert who["bob"].req("POST", f"/ask/{iid}/file/{fid}", body)[0] == 403
    f = who["alice"].form(f"/ask/{iid}")
    assert [who["alice"].press(f, "파일 끄기")[0] for _ in range(2)] == [303, 303]
    code, _, text = who["bob"].get(f"/ask/{iid}/file/{fid}")
    assert code == 410 and "기한이 지났다" in text
    page = who["bob"].get(f"/ask/{iid}")[2]
    assert "기한이 지났다" in page and f'href="/ask/{iid}/file/{fid}"' not in page and "a.txt" in page


def test_file_without_a_body_says_so(run, who):
    iid = make_ask(run, files=1)
    fid = run.conn.execute("SELECT id FROM ask_file").fetchone()[0]
    code, _, text = who["bob"].get(f"/ask/{iid}/file/{fid}")
    assert code == 404 and "파일이 없다" in text


# ── 요청 하나 ─────────────────────────────────────────────────────────

def test_answer_all_at_once_without_an_agent(run, who):
    b, iid = who["bob"], sent(run, who)
    f = b.form(f"/ask/{iid}")
    assert f.get("o-2") is None                               # 사람 물음은 아무것도 안 골라 둔다
    got = [b.press(f, "답 보내기", **ANSWERS) for _ in range(2)]
    assert [(g[0], g[1].getheader("Location")) for g in got] == [(303, f"/ask/{iid}")] * 2
    assert [(q["answer"], q["answer_opt"]) for q in view(run, iid)["questions"]] == [("있다", None), ("된다", 1), ("12", None)]
    text = b.get(f"/ask/{iid}")[2]
    assert f"[팀원 요청 #{iid}] 답 3개 보냄 " in text and "답을 보냈다" in text
    assert "답 보내기" not in Form(text).buttons
    assert "확인하고 끝내기" in who["alice"].form(f"/ask/{iid}").buttons


def test_agent_draft_is_marked_editable_and_only_for_its_owner(run, who):
    iid = sent(run, who)
    answer_draft(run, iid, [{"seq": 1, "answer": "초안 답", "basis": "a.sql:3"}, {"seq": 3, "answer": "권한이 없다", "unsure": True}])
    text = who["bob"].get(f"/ask/{iid}")[2]
    f = Form(text)
    assert text.count("Claude 초안") == 2 and (f.get("a-1"), f.get("b-1"), f.get("u-3")) == ("초안 답", "a.sql:3", "1")
    for other in ("alice", "carol"):
        assert "초안 답" not in who[other].get(f"/ask/{iid}")[2]
    assert who["bob"].press(f, "답 보내기", a_1="고친 답", o_2="2", t=None)[0] == 303
    assert [q["answer"] for q in view(run, iid)["questions"]] == ["고친 답\n근거: a.sql:3", "안 된다", "확인 못 함 — 권한이 없다"]


def marked(text):
    """「Claude 초안」 표가 선 물음 번호들."""
    cards = re.split(r'<div class="card q[^"]*" id="q(\d+)">', text)
    return [int(n) for n, body in zip(cards[1::2], cards[2::2]) if "Claude 초안" in body.split("</form>", 1)[0]]


CHOICE = [{"kind": "fact", "title": "어느 쪽인가?", "options": ["개발", "운영"]}, {"kind": "fact", "title": "까닭은?", "options": []}]


def test_mark_stays_on_the_row_the_person_did_not_touch(run, who):
    b, iid = who["bob"], sent(run, who)
    answer_draft(run, iid, [{"seq": 1, "answer": "Claude 답 1"}, {"seq": 3, "answer": "Claude 답 3\r\n둘째 줄", "basis": "a.sql:3"}])
    text = b.get(f"/ask/{iid}")[2]
    assert marked(text) == [1, 3]
    assert b.press(Form(text), "저장", a_1="사람이 고친 답")[0] == 303
    text = b.get(f"/ask/{iid}")[2]
    assert marked(text) == [3] and Form(text).get("a-1") == "사람이 고친 답"
    assert b.press(Form(text), "되묻기", o_2="1", text_ask_back="어느 DB 인가?")[0] == 303       # 되묻기도 쓰던 답을 저장한다
    assert who["alice"].press(who["alice"].form(f"/ask/{iid}"), "다시 보내기", text_resend="운영")[0] == 303
    assert marked(b.get(f"/ask/{iid}")[2]) == [3]


def test_agent_answer_that_only_picked_an_option_is_marked(run, who):
    b, iid = who["bob"], sent(run, who, items=CHOICE)
    answer_draft(run, iid, [{"seq": 1, "opt": 2}, {"seq": 2}])
    text = b.get(f"/ask/{iid}")[2]
    assert Form(text).get("o-1") == "2" and marked(text) == [1]            # 빈 줄에는 표가 없다
    assert b.press(Form(text), "저장", o_1="1")[0] == 303
    assert marked(b.get(f"/ask/{iid}")[2]) == []


def test_person_row_stays_unmarked_after_claude_uploads_another(run, who):
    b, iid = who["bob"], sent(run, who)
    assert b.press(b.form(f"/ask/{iid}"), "저장", a_1="사람이 쓴 답")[0] == 303
    answer_draft(run, iid, [{"seq": 3, "answer": "Claude 답"}], rev=1)
    assert marked(b.get(f"/ask/{iid}")[2]) == [3]


def test_refused_form_keeps_the_mark_only_on_untouched_rows(run, who):
    """거절된 화면도 줄마다 표를 단다. 그사이 Claude 가 다시 올려도 사람이 안 만진 앞 글은 Claude 의 글로 보인다."""
    b, iid = who["bob"], sent(run, who)
    d = answer_draft(run, iid, [{"seq": 1, "answer": "Claude 답 1"}, {"seq": 3, "answer": "Claude 답 3"}])
    f = b.form(f"/ask/{iid}")
    code, _, text = b.press(f, "답 보내기", a_1="사람이 고친 답")
    assert code == 422 and marked(text) == [3]
    answer_draft(run, iid, [{"seq": 3, "answer": "Claude 가 다시 쓴 답 3"}], rev=d["rev"])
    code, _, text = b.press(Form(text), "답 보내기", o_2="1")
    assert code == 409 and marked(text) == [3] and Form(text).get("a-3") == "Claude 답 3" and "Claude 가 다시 쓴 답 3" in text


def test_old_claude_text_saved_after_a_conflict_keeps_the_mark(run, who):
    """충돌 화면에서 앞 Claude 글을 그대로 두고 저장해도 그 글은 Claude 의 글이다. 저장된 글(새 초안)과는 다르므로 폼의 지문으로 안다."""
    b, iid = who["bob"], sent(run, who)
    d = answer_draft(run, iid, [{"seq": 1, "answer": "Claude 답 1"}, {"seq": 3, "answer": "Claude 답 3"}])
    f = b.form(f"/ask/{iid}")
    answer_draft(run, iid, [{"seq": 3, "answer": "Claude 가 다시 쓴 답 3"}], rev=d["rev"])
    text = b.press(f, "답 보내기", a_1="사람이 고친 답")[2]
    assert b.press(Form(text), "저장")[0] == 303
    text = b.get(f"/ask/{iid}")[2]
    assert (Form(text).get("a-1"), Form(text).get("a-3")) == ("사람이 고친 답", "Claude 답 3") and marked(text) == [3]
    assert b.press(Form(text), "저장", a_3="사람이 고친 답 3")[0] == 303 and marked(b.get(f"/ask/{iid}")[2]) == []


def test_taking_the_new_draft_brings_its_mark(run, who):
    """「새 초안의 글로 바꾸기」는 숨은 지문도 바꾼다 — 그 뒤 다른 칸 때문에 거절돼도 가져온 Claude 글에 표가 선다."""
    b, iid = who["bob"], sent(run, who)
    f = b.form(f"/ask/{iid}")
    answer_draft(run, iid, [{"seq": 3, "answer": "새로 온 답 3"}])
    text = b.press(f, "답 보내기", a_3="사람이 친 답 3")[2]
    g, key = Form(text), re.search(r'<span data-for="ai-3" data-value="(\w+)"></span>', text)[1]
    assert marked(text) == [] and g.get("ai-3") == ""                  # 지문이 들어갈 숨은 칸이 이미 서 있어야 단추가 채운다
    code, _, text = b.press(g, "답 보내기", a_3="새로 온 답 3", ai_3=key)
    assert code == 422 and marked(text) == [3]


def test_wrong_fingerprint_marks_nothing(run, who):
    b, iid = who["bob"], sent(run, who)
    assert b.press(b.form(f"/ask/{iid}"), "저장", a_1="사람이 쓴 답", ai_1="0" * 16)[0] == 303
    assert marked(b.get(f"/ask/{iid}")[2]) == []


def test_new_draft_that_only_changes_the_option_is_shown(run, who):
    b, iid = who["bob"], sent(run, who, items=CHOICE)
    d = answer_draft(run, iid, [{"seq": 1, "opt": 1}, {"seq": 2, "answer": "까닭"}])
    f = b.form(f"/ask/{iid}")
    answer_draft(run, iid, [{"seq": 1, "opt": 2}], rev=d["rev"])
    code, _, text = b.press(f, "답 보내기")
    assert code == 409 and "고른 보기: 운영" in text and Form(text).get("o-1") == "1"


def test_request_draft_does_not_claim_who_wrote_all_of_it(run, who):
    """초안의 주체는 마지막에 저장한 쪽 하나뿐이다 — 한 칸만 고친 사람에게 「내가 쓴 초안」이라고 말하지 않는다."""
    a, did = who["alice"], draft(run)
    assert "마지막으로 Claude 가 저장했다" in a.get(f"/ask/draft/{did}")[2] and "Claude 가 저장한 초안" in a.get("/asks")[2]
    assert a.press(a.form(f"/ask/draft/{did}"), "저장", title="제목만 고침")[0] == 303
    page, rows = a.get(f"/ask/draft/{did}")[2], a.get("/asks")[2]
    assert "마지막으로 내가 저장했다" in page and "내가 저장한 초안" in rows
    assert "내가 쓰는 초안" not in page and "내가 쓴 초안" not in rows


def test_rev_conflict_on_answer_keeps_typed_and_shows_new_next_to_it(run, who):
    b, iid = who["bob"], sent(run, who)
    f = b.form(f"/ask/{iid}")
    answer_draft(run, iid, [{"seq": 1, "answer": "새로 온 초안", "basis": "새 근거"}])
    code, _, text = b.press(f, "답 보내기", **{**ANSWERS, "a_1": "사람이 친 답"})
    g = Form(text)
    assert code == 409 and "새로 온 초안" in text and "새 근거" in text
    assert (g.get("a-1"), g.get("o-2"), g.get("a-3")) == ("사람이 친 답", "1", "12")
    assert view(run, iid)["state"] == "waiting"
    assert b.press(g, "답 보내기")[0] == 303 and view(run, iid)["questions"][0]["answer"] == "사람이 친 답"


def test_incomplete_answer_does_not_hide_a_newer_draft(run, who):
    """다른 까닭으로 거절된 화면도 사람이 읽은 초안의 차례를 그대로 들고 있어, 그사이 온 초안을 말없이 덮지 않는다."""
    b, iid = who["bob"], sent(run, who)
    f = b.form(f"/ask/{iid}")
    code, _, text = b.press(f, "되묻기", a_1="친 답", text_ask_back="")
    assert code == 422 and Form(text).get("a-1") == "친 답"
    f = Form(b.get(f"/ask/{iid}")[2])
    answer_draft(run, iid, [{"seq": 1, "answer": "새 초안"}], rev=int(f.get("rev")))
    assert b.press(f, "답 보내기", **ANSWERS)[0] == 409


def test_incomplete_answer_points_at_the_question(run, who):
    b, iid = who["bob"], sent(run, who)
    code, _, text = b.press(b.form(f"/ask/{iid}"), "답 보내기", a_1="친 답", o_2="1")
    g = Form(text)
    assert code == 422 and 'href="#q3"' in text and (g.get("a-1"), g.get("o-2")) == ("친 답", "1")


def test_save_keeps_answers_for_later(run, who):
    b, iid = who["bob"], sent(run, who)
    f = b.form(f"/ask/{iid}")
    assert [b.press(f, "저장", a_1="반쯤", o_2="2")[0] for _ in range(2)] == [303, 303]
    text = b.get(f"/ask/{iid}")[2]
    g = Form(text)
    assert (g.get("a-1"), g.get("o-2")) == ("반쯤", "2") and "Claude 초안" not in text
    assert asks_api.asks.ask_of(run.conn, iid)["state"] == "waiting"


def test_ask_back_resend_answer_and_typed_answers_survive(run, who):
    a, b, iid = who["alice"], who["bob"], sent(run, who)
    f = b.form(f"/ask/{iid}")
    assert [b.press(f, "되묻기", a_1="쓰던 답", text_ask_back="어느 DB 인가?")[0] for _ in range(2)] == [303, 303]
    text = a.get(f"/ask/{iid}")[2]
    assert "어느 DB 인가?" in text and view(run, iid)["back_count"] == 1
    assert a.press(Form(text), "다시 보내기", text_resend="운영 DB 다")[0] == 303
    text = b.get(f"/ask/{iid}")[2]
    assert "운영 DB 다" in text and Form(text).get("a-1") == "쓰던 답"


def test_ask_more_adds_a_round_and_groups_by_round(run, who):
    a, b, iid = who["alice"], who["bob"], sent(run, who)
    b.press(b.form(f"/ask/{iid}"), "답 보내기", **ANSWERS)
    f = a.form(f"/ask/{iid}")
    code, _, text = a.press(f, "물음 더하기", t_1="하나 더", k_1="fact")
    g = Form(text)
    assert code == 200 and (g.get("t-1"), g.get("t-2")) == ("하나 더", "") and view(run, iid)["state"] == "answered"
    assert a.press(g, "다시 묻기", t_2="둘 더", k_2="person")[0] == 303
    text = b.get(f"/ask/{iid}")[2]
    assert "물음 2차" in text and "물음 1차" in text and text.index("하나 더") < text.index("표가 있나?")
    assert Form(text).get("a-4") == "" and Form(text).get("a-1") is None
    assert "물음 2개" in a.get(f"/ask/{iid}")[2]                  # 한 줄은 이번에 물은 수를 말한다


def test_text_in_another_box_is_not_silently_dropped(run, who):
    a, b, iid = who["alice"], who["bob"], sent(run, who)
    code, _, text = b.press(b.form(f"/ask/{iid}"), "답 보내기", **ANSWERS, text_decline="휴가다")
    assert code == 422 and Form(text).get("text_decline") == "휴가다" and view(run, iid)["state"] == "waiting"
    assert b.press(Form(text), "답 보내기", text_decline="")[0] == 303
    code, _, text = a.press(a.form(f"/ask/{iid}"), "확인하고 끝내기", t_1="물어볼 것")
    assert code == 422 and Form(text).get("t-1") == "물어볼 것" and view(run, iid)["state"] == "answered"


def test_back_limit_hides_the_button_and_refuses_in_words(run, who):
    b, iid = who["bob"], sent(run, who)
    f = b.form(f"/ask/{iid}")
    run.conn.execute("UPDATE ask SET back_count=3 WHERE issue_id=?", (iid,))
    run.conn.commit()
    code, _, text = b.press(f, "되묻기", text_ask_back="한 번 더")
    assert code == 409 and "세 번" in text and "한 번 더" in text
    assert "되묻기" not in b.form(f"/ask/{iid}").buttons


def test_decline_withdraw_and_close_buttons(run, who):
    a, b = who["alice"], who["bob"]
    one, two = sent(run, who), sent(run, who)
    assert b.press(b.form(f"/ask/{one}"), "지금은 답하지 못한다", text_decline="휴가다")[0] == 303
    text = a.get(f"/ask/{one}")[2]
    assert "휴가다" in text and a.press(Form(text), "확인하고 끝내기")[0] == 303
    assert view(run, one)["state"] == "closed" and not set(a.form(f"/ask/{one}").buttons) & {"확인하고 끝내기", "거두기"}
    assert a.press(a.form(f"/ask/{two}"), "거두기")[0] == 303 and view(run, two)["state"] == "closed"


def test_state_changed_meanwhile_keeps_the_text_to_copy(run, who):
    b, iid = who["bob"], sent(run, who)
    f = b.form(f"/ask/{iid}")
    who["alice"].press(who["alice"].form(f"/ask/{iid}"), "거두기")
    code, _, text = b.press(f, "답 보내기", **{**ANSWERS, "a_1": "보내지 못한 답"})
    assert code == 409 and "보내지 못한 답" in text and "답 보내기" not in Form(text).buttons


def test_edited_resubmit_of_a_sent_form_is_not_sent_and_says_so(run, who):
    """끝난 폼의 글을 고쳐 다시 누르면(같은 `op_id`, 다른 본문) 예외가 아니라 응답으로 409 가 온다 — 성공으로 읽지 않는다."""
    b, iid = who["bob"], sent(run, who)
    f = b.form(f"/ask/{iid}")
    assert b.press(f, "답 보내기", **ANSWERS)[0] == 303
    code, _, text = b.press(f, "답 보내기", **{**ANSWERS, "a_1": "고친 답"})
    assert code == 409 and "고친 답" in text and view(run, iid)["questions"][0]["answer"] == "있다"


def test_viewer_sees_no_buttons_and_no_drafts(run, who):
    iid = sent(run, who)
    answer_draft(run, iid, [{"seq": 1, "answer": "초안 답"}])
    text = who["carol"].get(f"/ask/{iid}")[2]
    main = text.split("<main", 1)[1]
    assert "표가 있나?" in main and "<button" not in main and "<textarea" not in main and "<form" not in main and "초안 답" not in main
    body = urllib.parse.urlencode({"token": who["carol"].csrf, "do": "withdraw", "op_id": "c1"})
    assert who["carol"].req("POST", f"/ask/{iid}", body)[0] == 403 and view(run, iid)["state"] == "waiting"


def test_foreign_text_is_shown_as_text(run, who):
    items = [{"kind": "person", "title": f"물음 {XSS}", "options": [f"보기 {XSS}", "http://evil.example/"]}]
    iid = sent(run, who, title=f"제목 {XSS}", body=f"본문 {XSS} http://evil.example/ </textarea>{XSS}", items=items)
    for path, w in ((f"/ask/{iid}", "bob"), (f"/ask/{iid}", "carol"), (f"/ask/{iid}", "alice"), ("/asks", "bob"), ("/asks", "alice")):
        text = who[w].get(path)[2]
        assert XSS not in text and "&lt;script&gt;" in text and 'href="http://evil' not in text, (path, w)
    did = draft(run, title=XSS, body=f"</textarea>{XSS}", items=items, to=XSS, repo=XSS, viewers=[XSS], visible="picked", due_at=XSS)
    assert XSS not in who["alice"].get(f"/ask/draft/{did}")[2]


def test_disabled_recipient_leaves_the_sender_a_way_out(run, who):
    a, iid = who["alice"], sent(run, who)
    who["bob"].press(who["bob"].form(f"/ask/{iid}"), "되묻기", text_ask_back="무엇?")
    run.conn.execute("UPDATE user SET disabled=1 WHERE github_login='bob'")
    run.conn.commit()
    code, _, text = a.press(a.form(f"/ask/{iid}"), "다시 보내기", text_resend="설명이다")
    assert code == 422 and Form(text).get("text_resend") == "설명이다" and "거두" in text
    assert a.press(Form(text), "거두기", text_resend="")[0] == 303


def test_no_internal_words_on_any_page(run, who):
    iid, did = sent(run, who), draft(run)
    who["bob"].press(who["bob"].form(f"/ask/{iid}"), "답 보내기", **ANSWERS)
    for text in (who["alice"].get("/asks")[2], who["alice"].get(f"/ask/draft/{did}")[2], who["alice"].get(f"/ask/{iid}")[2],
                 who["bob"].get(f"/ask/{iid}")[2]):
        shown = re.sub(r"<(style|script)\b.*?</\1>|<[^>]+>", " ", text, flags=re.S)
        assert not re.search(r"\brev\b|op_id|scope|\bseq\b|\ballow\b|waiting|answered|asked_back", shown), shown


def anchors(text):
    """거절 카드가 짚은 자리들 — 자리마다 그 화면에 하나씩 있어야 한다."""
    card = text.split('role="alert">', 1)[1].split("<h1", 1)[0]
    got = re.findall(r'<a href="#([^"]+)"', card)
    assert got and all(text.count(f' id="{x}"') == 1 for x in got), got
    return got


def test_every_place_a_refusal_points_at_is_on_the_page(run, who):
    a, b, iid = who["alice"], who["bob"], sent(run, who)
    answer_draft(run, iid, [{"seq": 1, "answer": "Claude 답"}])
    f = b.form(f"/ask/{iid}")
    assert anchors(b.press(f, "되묻기", text_ask_back="")[2]) == ["f-text"]
    assert anchors(b.press(f, "답 보내기", **{**ANSWERS, "a_1": SECRET})[2]) == ["q1"]
    assert anchors(b.press(f, "되묻기", text_ask_back=SECRET)[2]) == ["f-text"]
    f = b.form(f"/ask/{iid}")
    answer_draft(run, iid, [{"seq": 3, "answer": "새로 온 답"}], rev=int(f.get("rev")))
    assert anchors(b.press(f, "답 보내기", o_2="1")[2]) == ["q3"]              # 새 초안이 선 물음으로 간다
    assert b.press(b.form(f"/ask/{iid}"), "답 보내기", **ANSWERS)[0] == 303
    f = a.form(f"/ask/{iid}")
    assert anchors(a.press(f, "다시 묻기", t_1="", p_1="보기만")[2]) == ["n1"]   # 이미 답한 물음 1 이 아니라 새 물음 칸
    assert anchors(a.press(f, "다시 묻기", t_1=SECRET)[2]) == ["n1"]


def test_viewer_is_told_what_happened(run, who):
    iid = sent(run, who)
    assert "Bob 님의 답을 기다린다" in who["carol"].get(f"/ask/{iid}")[2]
    assert who["bob"].press(who["bob"].form(f"/ask/{iid}"), "답 보내기", **ANSWERS)[0] == 303
    text = who["carol"].get(f"/ask/{iid}")[2]
    assert "Bob 님이 답했다" in text and "기다린다" not in text


def test_every_refusal_has_words():
    """Task 3 의 오류 표 — 코드마다 사람이 다음에 할 일이 있는 글이 서고, 안쪽 이름은 안 나온다."""
    for code in ("rev_changed", "incomplete", "secret_found", "unknown_person", "unknown_repo", "to_self", "bad_due", "bad_option",
                 "back_limit", "bad_state", "op_conflict", "scrub_missing", "file_missing", "too_large", "closed_item", "bad_answer",
                 "not_waiting", "not_yours", "not_sender", "db_busy", "bad_request", "too_many_drafts", "too_many_files", "id_ceiling"):
        said = asks_portal.why(ApiError(400, code, "rev 는 op_id"))
        assert said and "rev" not in said and "op_id" not in said, code


# ── 저장·파일 끄기는 다른 칸에 친 글을 버리지 않는다 ───────────────────

def test_save_keeps_text_typed_in_other_boxes(run, who):
    b, iid = who["bob"], sent(run, who)
    f = b.form(f"/ask/{iid}")
    code, _, text = b.press(f, "저장", a_1="쓰던 답", text_ask_back="되묻는 글", text_decline="못 하는 까닭")
    assert code == 200 and "되묻는 글" in text and "못 하는 까닭" in text
    got = Form(text)
    assert got.get("a-1") == "쓰던 답"
    saved = run.conn.execute("SELECT rev, body FROM ask_draft WHERE kind='answer' AND issue_id=?", (iid,)).fetchone()
    assert "쓰던 답" in saved["body"] and int(got.get("rev")) == saved["rev"]       # 다시 그린 폼은 저장 뒤의 rev 를 든다
    again = b.press(got, "저장", a_1="쓰던 답 둘", text_ask_back="", text_decline="")       # 글을 지우고 저장하면 보통대로 303 — 자기 저장에 rev_changed 로 걸리지 않는다
    assert again[0] == 303
    assert b.press(Form(b.get(f"/ask/{iid}")[2]), "되묻기", text_ask_back="되묻는 글")[0] == 303


def test_save_without_other_text_still_redirects(run, who):
    b, iid = who["bob"], sent(run, who)
    assert b.press(b.form(f"/ask/{iid}"), "저장", a_1="쓰던 답")[0] == 303


def test_file_off_keeps_text_typed_in_other_boxes_and_still_turns_it_off(run, who):
    did = draft(run)
    who["alice"].upload(did, "a.txt", b"hi")
    iid = int(who["alice"].press(who["alice"].form(f"/ask/draft/{did}"), "Bob에게 보내기")[1].getheader("Location").rsplit("/", 1)[1])
    fid = view(run, iid)["files"][0]["id"]
    code, _, text = who["alice"].press(who["alice"].form(f"/ask/{iid}"), "파일 끄기", text_withdraw="거두는 까닭을 쓰던 중")
    assert code == 200 and "거두는 까닭을 쓰던 중" in text
    assert who["bob"].get(f"/ask/{iid}/file/{fid}")[0] == 410          # 글이 있어도 파일은 꺼진다


def test_file_off_shows_the_typed_text_when_its_box_is_gone(run, who):
    """글을 쓰는 사이 답이 와서 「거두기」 칸이 없어졌으면, 파일을 끄면서 쓰던 글을 따로 보인다."""
    did = draft(run)
    who["alice"].upload(did, "a.txt", b"hi")
    iid = int(who["alice"].press(who["alice"].form(f"/ask/draft/{did}"), "Bob에게 보내기")[1].getheader("Location").rsplit("/", 1)[1])
    fid = view(run, iid)["files"][0]["id"]
    old = who["alice"].form(f"/ask/{iid}")
    assert who["bob"].press(who["bob"].form(f"/ask/{iid}"), "답 보내기", **ANSWERS)[0] == 303
    code, _, text = who["alice"].press(old, "파일 끄기", text_withdraw="거두는 까닭을 쓰던 중")
    assert code == 200 and "거두는 까닭을 쓰던 중" in text and "보내지 못한 글" in text
    assert who["bob"].get(f"/ask/{iid}/file/{fid}")[0] == 410


@pytest.mark.parametrize("answered", [False, True])
def test_refused_file_off_keeps_the_typed_text(run, who, monkeypatch, answered):
    """끄기가 거절돼도 쓰던 글이 남는다 — 그 칸이 그대로 있든, 그사이 답이 와서 없어졌든."""
    did = draft(run)
    who["alice"].upload(did, "a.txt", b"hi")
    iid = int(who["alice"].press(who["alice"].form(f"/ask/draft/{did}"), "Bob에게 보내기")[1].getheader("Location").rsplit("/", 1)[1])
    old = who["alice"].form(f"/ask/{iid}")
    if answered:
        assert who["bob"].press(who["bob"].form(f"/ask/{iid}"), "답 보내기", **ANSWERS)[0] == 303

    def fail(*_a, **_k):
        raise db.DbBusy("x")
    monkeypatch.setattr(askfile, "off", fail)
    code, _, text = who["alice"].press(old, "파일 끄기", text_withdraw="거두는 까닭을 쓰던 중")
    assert code == 503 and "거두는 까닭을 쓰던 중" in text and ("보내지 못한 글" in text) == answered


@pytest.mark.parametrize("error", [db.DbBusy, db.IoError])
def test_failing_tidy_does_not_cost_the_typed_text(run, who, monkeypatch, error):
    """쓰기 앞의 정리가 잠금·디스크로 실패해도 「답 보내기」는 친 글을 받는다 — 정리는 다음 쓰기가 다시 한다."""
    b, iid = who["bob"], sent(run, who)

    def fail(*_a, **_k):
        raise error("x")
    monkeypatch.setattr(askfile, "sweep", fail)
    assert b.press(b.form(f"/ask/{iid}"), "답 보내기", **ANSWERS)[0] == 303
    assert view(run, iid)["questions"][0]["answer"] == "있다"


def test_recipient_gets_the_close_button_only_when_the_asker_is_disabled(run, who):
    iid = sent(run, who)
    b = who["bob"]
    assert b.press(b.form(f"/ask/{iid}"), "답 보내기", **ANSWERS)[0] == 303
    assert "확인하고 끝내기" not in b.form(f"/ask/{iid}").buttons             # 물은 사람이 켜져 있으면 그 사람 몫이다
    run.conn.execute("UPDATE user SET disabled=1 WHERE github_login='alice'")
    run.conn.commit()
    assert b.press(b.form(f"/ask/{iid}"), "확인하고 끝내기")[0] == 303
    assert view(run, iid)["state"] == "closed"
