"""같은 마크는 한 번만 담긴다(`markonce`, 이슈 #20568) — 답을 못 듣고 떠난 화면의 마크가 다음 화면에서 또 와도 조각이 둘 생기지 않는다."""
import json
import threading
import urllib.parse

import pytest

import console
import markonce
from helpers import LiveConsole
from test_inbox import _mark, _multipart
from test_sessionchat_routes import _get, _issue, _post, _post_form, env, sock  # noqa: F401 — 픽스처

ID, AT = "k3x9ab12", "/inbox/mark"


@pytest.fixture(autouse=True)
def _clean():
    markonce.reset()
    yield
    markonce.reset()


class Fn:
    """부른 수를 세는 처리기 — 답은 부를 때마다 다르다."""

    def __init__(self, code=200):
        self.n, self.code = 0, code

    def __call__(self):
        self.n += 1
        return (200, {"id": self.n}) if self.code == 200 else (self.code, {"error": "꽉 찼다"})


# ── run ──────────────────────────────────────────────────────────────────────

def test_same_id_and_content_runs_once():
    f = Fn()
    assert [markonce.run(AT, ID, "글", {"pic1": b"a"}, f) for _ in range(3)] == [(200, {"id": 1})] * 3
    assert f.n == 1


@pytest.mark.parametrize("payload,pics", [("다른 글", {"pic1": b"a"}), ("글", {"pic1": b"b"}), ("글", {}), ("글", {"pic2": b"a"})])
def test_same_id_with_other_content_runs_again(payload, pics):
    f = Fn()
    markonce.run(AT, ID, "글", {"pic1": b"a"}, f)
    assert markonce.run(AT, ID, payload, pics, f) == (200, {"id": 2})


def test_the_two_routes_do_not_share_an_id():
    f = Fn()
    markonce.run(AT, ID, "글", {}, f)
    assert markonce.run("/issues/7/sessionchat/mark", ID, "글", {}, f) == (200, {"id": 2})
    assert markonce.state("/issues/8/sessionchat/mark", ID) == {"state": "none"}


def test_the_answer_is_a_copy():
    markonce.run(AT, ID, "글", {}, Fn())
    markonce.run(AT, ID, "글", {}, Fn())[1]["id"] = 99
    markonce.state(AT, ID)["answer"]["id"] = 99
    assert markonce.run(AT, ID, "글", {}, Fn()) == (200, {"id": 1})


def test_requests_at_the_same_time_run_once_and_share_the_answer():
    gate, inside, got = threading.Event(), threading.Event(), []

    def slow():
        inside.set()
        assert gate.wait(10)
        return f()
    f = Fn()
    ts = [threading.Thread(target=lambda: got.append(markonce.run(AT, ID, "글", {}, slow))) for _ in range(5)]
    for t in ts:
        t.start()
    assert inside.wait(10) and markonce.state(AT, ID) == {"state": "busy"}
    gate.set()
    for t in ts:
        t.join(10)
    assert f.n == 1 and got == [(200, {"id": 1})] * 5


def test_waiting_too_long_is_refused_not_run_twice():
    gate, inside, f = threading.Event(), threading.Event(), Fn()
    t = threading.Thread(target=lambda: markonce.run(AT, ID, "글", {}, lambda: (inside.set(), gate.wait(10), f())[2]))
    t.start()
    assert inside.wait(10)
    assert markonce.run(AT, ID, "글", {}, f, wait=0.05) == (409, {"error": markonce.BUSY}) and f.n == 0
    gate.set()
    t.join(10)
    assert f.n == 1


def test_a_failure_is_not_remembered():
    bad, good = Fn(500), Fn()
    assert markonce.run(AT, ID, "글", {}, bad)[0] == 500 and markonce.state(AT, ID) == {"state": "none"}

    def boom():
        raise RuntimeError("죽었다")
    with pytest.raises(RuntimeError):
        markonce.run(AT, ID, "글", {}, boom)
    assert markonce.state(AT, ID) == {"state": "none"}
    assert markonce.run(AT, ID, "글", {}, good) == (200, {"id": 1})


def test_a_later_failure_keeps_what_was_taken_before():
    """자리를 더해 다시 보낸 것이 실패해도 앞서 받은 것은 받은 것이다 — 다음 화면이 그 자리를 또 안 보낸다."""
    markonce.run(AT, ID, "글", {}, Fn())
    markonce.run(AT, ID, "더한 글", {}, Fn(500))
    assert markonce.state(AT, ID) == {"state": "done", "answer": {"id": 1}, "payload": "글"}


def test_memory_is_bounded_by_count_and_age():
    now = [1000.0]
    clock, f = (lambda: now[0]), Fn()
    for i in range(markonce.KEEP + 5):
        markonce.run(AT, f"mark{i:06d}", "글", {}, f, clock=clock)
    assert len(markonce._seen) == markonce.KEEP
    assert markonce.state(AT, "mark000004", clock=clock) == {"state": "none"}
    last = f"mark{markonce.KEEP + 4:06d}"
    assert markonce.state(AT, last, clock=clock)["state"] == "done"
    now[0] += markonce.AGE_S + 1
    assert markonce.state(AT, last, clock=clock) == {"state": "none"}
    n = f.n
    markonce.run(AT, last, "글", {}, f, clock=clock)
    assert f.n == n + 1 and len(markonce._seen) == 1


def test_up_counts_from_when_the_memory_began():
    a = markonce.up()
    assert 0 <= a and markonce.up(clock=lambda: markonce._born + 90) == 90


def test_a_long_payload_is_not_kept():
    markonce.run(AT, ID, "가" * (markonce.TEXT_KEEP + 1), {}, Fn())
    assert markonce.state(AT, ID) == {"state": "done", "answer": {"id": 1}, "payload": ""}


@pytest.mark.parametrize("mid", ["", None, "short", "x" * 65, "X" * 10, "../../etc", "ab12cd34\n", "가나다라마바사아"], ids=range(8))
def test_a_missing_or_malformed_id_just_runs(mid):
    f = Fn()
    assert [markonce.run(AT, mid, "글", {}, f)[1]["id"] for _ in range(2)] == [1, 2]
    assert markonce._seen == {} and markonce.state(AT, mid) == {"state": "none"}


def test_the_browser_id_fits():
    """`wdMarkStore` 의 id 가 이 꼴이 아니면 막이가 조용히 꺼진다."""
    import ui
    from test_sessionchat_js import _node
    fn = ui.MARK_STORE_JS[ui.MARK_STORE_JS.index("function rand("):].split("\n", 1)[0]
    ids = _node(fn + "\nconsole.log(JSON.stringify([0,1,2,3,4,5,6,7].map(function(){ return rand(); })));")
    assert len(set(ids)) == 8 and all(markonce.ID_RE.fullmatch(i) for i in ids), ids


# ── 라우트 ───────────────────────────────────────────────────────────────────

def _ask(c, mid, at=None):
    q = {"id": mid, **({"at": at} if at else {})}
    code, _h, body = _get(c.base, "/inbox/mark?" + urllib.parse.urlencode(q))
    assert code == 200
    sent = json.loads(body)["sent"]
    if sent["state"] == "none":              # 모른다고 할 때만 기억이 몇 초째인지 함께 준다
        assert sent.pop("up") >= 0
    return sent


def _marks(conn):
    return conn.execute("SELECT id FROM issue WHERE kind='idea' AND parent_id IS NOT NULL").fetchall()


def test_inbox_route_takes_a_mark_once(conn, monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    form, more = {"token": "tok", "id": ID, "payload": _mark()}, {"token": "tok", "id": ID, "payload": _mark(memo="더 적었다")}
    with LiveConsole() as c:
        assert _ask(c, ID) == {"state": "none"}
        one, two = (json.loads(_post_form(c.base, AT, form)[2]) for _ in range(2))
        assert one == two and one["n"] == 1 and len(_marks(conn)) == 1
        assert _ask(c, ID, AT) == {"state": "done", "answer": one, "payload": form["payload"]}
        # 같은 id 라도 그림이 붙은 것은 다른 내용이다
        data, ct = _multipart(more, [("pic1", "pic1.jpg", b"\xff\xd8\xff\xe0" + b"j" * 32)])
        assert json.loads(_post(c.base, AT, data, ct, True)[2])["n"] == 2 and len(_marks(conn)) == 2
        assert _post_form(c.base, AT, {**more, "token": "bad"})[0] == 403
        assert "sent" not in json.loads(_get(c.base, AT)[2])


def test_inbox_route_makes_one_of_requests_at_the_same_time(conn, monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    form, got = {"token": "tok", "id": ID, "payload": _mark()}, []
    with LiveConsole() as c:
        ts = [threading.Thread(target=lambda: got.append(json.loads(_post_form(c.base, AT, form)[2]))) for _ in range(4)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(20)
    assert len(got) == 4 and all(g == got[0] for g in got) and len(_marks(conn)) == 1


@pytest.mark.parametrize("mid", [None, "", "!!", "z" * 4000], ids=["없음", "빈 것", "꼴", "길다"])
def test_inbox_route_with_no_or_bad_id_works_as_before(conn, monkeypatch, mid):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    form = {"token": "tok", "payload": _mark(), **({} if mid is None else {"id": mid})}
    with LiveConsole() as c:
        ns = [json.loads(_post_form(c.base, AT, form)[2])["n"] for _ in range(2)]
        if mid:
            assert _ask(c, mid) == {"state": "none"}
    assert ns == [1, 2]


def test_session_route_sends_a_mark_once(env, sock, monkeypatch):  # noqa: F811 — 픽스처
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    iid, sent = _issue(), []

    def fake(i, payload, pics=None):
        sent.append((i, payload))
        return 200, {"ok": True, "note": "세션에 보냈다"}
    monkeypatch.setattr(console, "sessionchat_mark_send", fake)
    p, form = f"/issues/{iid}/sessionchat/mark", {"token": "tok", "id": ID, "payload": _mark()}
    with LiveConsole() as c:
        got = [_post_form(c.base, p, form)[2] for _ in range(2)]
        assert got[0] == got[1] and len(sent) == 1
        assert _ask(c, ID, p)["state"] == "done" and _ask(c, ID) == {"state": "none"}
        _post_form(c.base, p, {"token": "tok", "payload": _mark()})
    assert len(sent) == 2
