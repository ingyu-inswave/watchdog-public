"""발송처 `app`(이슈 #20594 판 1 Task 5) — 잠그기, 푼 글 짓기, 폰마다 보내기, 거두기. 팀 서버는 루프백 가짜다."""
import ast
import datetime
import http.server
import json
import os
import pathlib
import threading
import time
import types

import pytest

import app_view
import applink
import apppush
import fcm
import menucount
import notify
import pushrules
import retract
import tracker
from test_pushrules import _chat, _decision, _iso, _issue, _note

_real_post = apppush._post
FIX = json.loads((pathlib.Path(__file__).parent / "fixtures" / "app_sealed.json").read_text(encoding="utf-8"))
KEY = FIX[0]["key"]
BASE = "https://tower.example:8097"
TEAM = "https://team.example/watchdog"
LAN = "https://192.0.2.7/watchdog"
OK = (200, {})


@pytest.fixture(autouse=True)
def _site(monkeypatch):
    monkeypatch.delenv("WATCHDOG_NOTIFY_SINKS", raising=False)
    monkeypatch.setattr(apppush.config, "OPS_SVC_BASE", BASE)
    monkeypatch.setattr(apppush.config, "LEGACY_OPS_BASES", ("http://tower.example:8090",))
    monkeypatch.setattr(apppush.teamapi, "url", lambda: TEAM)


class _Team:
    """가짜 팀 서버 — 허가증마다 답(`(코드, 본문)` 이나 `h` 를 받는 함수)을 정한다. 정하지 않은 허가증은 200."""

    def __init__(self):
        self.answers, self.got, self.release = {}, [], threading.Event()
        team = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                team.got.append((self.path, body))
                ans = team.answers.get(body["permit"], OK)
                if callable(ans):
                    ans = ans(self)
                    if ans is None:
                        return
                self.reply(*ans)

            def do_GET(self):
                team.got.append((self.path, None))
                self.reply(200, {})

            def reply(self, code, obj, headers=()):
                raw = json.dumps(obj).encode() if not isinstance(obj, bytes) else obj
                self.send_response(code)
                for k, v in headers:
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *a):
                pass

        class S(http.server.ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, request, client_address):       # 시한이 지나 끊긴 쪽의 BrokenPipe 를 시험 출력에 안 찍는다
                pass

        self.srv = S(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}/watchdog"
        self.th = threading.Thread(target=self.srv.serve_forever, args=(0.02,), daemon=True)
        self.th.start()

    def close(self):
        self.release.set()
        self.srv.shutdown()
        self.srv.server_close()

    def silent(self, h):
        """답을 안 준다."""
        self.release.wait(30)

    def drip(self, h):
        """머리를 1초마다 한 줄씩 흘린다 — 소켓 한 번의 시한으로는 안 끊긴다."""
        h.wfile.write(b"HTTP/1.1 200 OK\r\n")
        for i in range(30):
            if self.release.wait(1):
                return
            h.wfile.write(b"X-Pad: %d\r\n" % i)
            h.wfile.flush()


@pytest.fixture
def team():
    t = _Team()
    yield t
    t.close()


def _phone(conn, server="", permit="", addr=""):
    out = applink.link(conn, applink.new_code(), "폰")
    pid = applink.who(conn, out["token"])["id"]
    applink.set_push(conn, pid, server, permit, addr)
    conn.execute("UPDATE app_phone SET push_at='' WHERE id=?", (pid,))
    conn.commit()
    return pid, out["key"]


def _errs(conn):
    return {r["permit"]: r["push_err"] for r in conn.execute("SELECT permit, push_err FROM app_phone")}


def _tags(conn):
    return {r["tag"]: r["closing"] for r in conn.execute("SELECT tag, closing FROM app_tag")}


def _stand(conn, *tags, at=None, rang_at="", closing=0):
    for t in tags:
        conn.execute("INSERT INTO app_tag(tag,at,rang_at,closing) VALUES(?,?,?,?)", (t, at or _iso(), rang_at, closing))
    conn.commit()


def _ms(at):
    return round(datetime.datetime.fromisoformat(at).timestamp() * 1000)


class _Screen:
    """폰 알림판 — 가짜 서버가 받은 글을 계약의 규칙(`close` 의 두 꼴, 이른 `at` 의 note)대로 차례로 먹인다."""

    def __init__(self, key):
        self.key, self.up = key, {}

    def feed(self, *got):
        for _, body in got:
            doc = json.loads(apppush.unseal(self.key, body["s"]))
            for one in doc["close"]:
                tag, till = one if isinstance(one, list) else (one, None)
                if till is None or (tag in self.up and _ms(self.up[tag]["at"]) <= till):
                    self.up.pop(tag, None)
            if doc["op"] == "note" and not (doc["tag"] in self.up and _ms(self.up[doc["tag"]]["at"]) > _ms(doc["at"])):
                self.up[doc["tag"]] = doc
        return {t: d["title"] for t, d in self.up.items()}


def _n(**kw):
    return {"kind": "done", "title": "제목", "body": "본문", "url": f"{BASE}/issues/3", "cls": "info", "mode": "quiet",
            "shaped": True, "seq": "n5", "slot": "i5", **kw}


def _dec(iid=7, **kw):
    return _n(**{"kind": "decision", "cls": "todo", "mode": "sound", "slot": f"wd.dec.{iid}", **kw})


# ── 잠그기 ───────────────────────────────────────────────────────────────────────────────────

def test_fixture_matches_contract():
    assert len(FIX) == 4
    for one in FIX:
        assert apppush.unseal(one["key"], one["sealed"]) == one["plain"].encode("utf-8")


def test_seal_roundtrip():
    plain = "한글 \n \"따옴표\"".encode()
    a, b = apppush.seal(KEY, plain), apppush.seal(KEY, plain)
    assert a != b and "\n" not in a                      # salt 가 매번 다르고 줄바꿈이 없다
    assert apppush.unseal(KEY, a) == apppush.unseal(KEY, b) == plain


def test_seal_tamper_raises():
    good = apppush.seal(KEY, b"abc")
    bad = ("A" if good[20] != "A" else "B").join((good[:20], good[21:]))
    for s in (bad, good[:-8], "", "AAAA", "한글", good + "\n!"):
        with pytest.raises(ValueError):
            apppush.unseal(KEY, s)
    with pytest.raises(ValueError):
        apppush.unseal("x" * 43, good)


def test_seal_key_not_in_argv(monkeypatch):
    calls, real = [], apppush.subprocess.run

    def spy(args, **kw):
        calls.append((args, kw))
        return real(args, **kw)

    monkeypatch.setattr(apppush.subprocess, "run", spy)
    pw = apppush._keys(KEY)[0].decode()
    apppush.unseal(KEY, apppush.seal(KEY, b"abc"))
    assert len(calls) == 2
    for args, kw in calls:
        seen = " ".join(args) + json.dumps(dict(kw.get("env") or os.environ))
        assert KEY not in seen and pw not in seen
        assert len(kw["pass_fds"]) == 1


# ── 주소 ─────────────────────────────────────────────────────────────────────────────────────

def test_app_path(conn):
    tracker.setting_set(conn, notify.RELAY_OWNER_KEY, "Kim")
    tracker.setting_set(conn, notify.RELAY_LAN_KEY, LAN)
    p = apppush.app_path
    assert p(f"{BASE}/issues/3?a=1#x") == "/issues/3?a=1#x"
    assert p(BASE) == "/" and p(f"{BASE}?a=1") == "/?a=1"
    assert p("http://tower.example:8090/merge") == "/merge"                     # 옮기기 전 주소
    assert p(f"{TEAM}/c/kim/issues/3") == "/issues/3" and p(f"{TEAM}/c/kim") == "/"
    assert p(f"{LAN}/c/kim/issues/3") == "/issues/3"                            # 물러선 날의 사내 주소
    for other in (f"{TEAM}/c/kimsh/issues/3", f"{TEAM}/c/lee/issues/3", f"{BASE}0/x", "https://example.com/c/kim/x", "/issues/3", ""):
        assert p(other) == other
    assert p(f"{BASE}//example.com/x") == "/example.com/x"                      # 앱 경로가 남의 주소로 읽히지 않게


def test_app_path_failure_keeps_the_note(conn, team, monkeypatch, capfd):
    """도메인 뿌리를 못 읽어도 알림은 원래 주소로 간다."""
    _, key = _phone(conn, team.url, "wdn_a")

    def broken(*a):
        raise RuntimeError("비밀글")

    monkeypatch.setattr(notify, "_ro_settings", broken)
    url = f"{TEAM}/c/kim/issues/3"
    assert apppush.app_path(url) == url
    assert apppush.send_note(_n(url=url)) is True
    assert json.loads(apppush.unseal(key, team.got[0][1]["s"]))["url"] == url
    err = capfd.readouterr().err
    assert "RuntimeError" in err and "비밀글" not in err


def test_app_path_without_owner():
    assert apppush.app_path(f"{TEAM}/c/kim/issues/3") == f"{TEAM}/c/kim/issues/3"


# ── 푼 글 ────────────────────────────────────────────────────────────────────────────────────

def test_compose_shape():
    d = apppush.compose(_n(body="첫 줄\r\n둘째 줄\x07"))
    assert list(d) == ["v", "op", "tag", "title", "body", "url", "ring", "at", "acts", "close"]
    assert (d["v"], d["op"], d["title"], d["body"], d["url"]) == (1, "note", "제목", "첫 줄\n둘째 줄", "/issues/3")
    assert datetime.datetime.fromisoformat(d["at"]).tzinfo is not None and len(d["at"].split(".")[1]) == len("123+09:00")
    assert (d["acts"], d["close"]) == ([], [])


def test_compose_tag_is_slot_then_seq():
    assert apppush.compose(_n())["tag"] == "i5"
    assert apppush.compose(_n(slot=None))["tag"] == "n5"
    a = apppush.compose(_n(slot=None, seq=None))["tag"]
    assert a and apppush.TAG_RE.fullmatch(a)                                      # 원장에 못 적은 알림도 빈 표지로 겹치지 않는다


@pytest.mark.parametrize("mode,cls,want", [
    ("sound", "info", True), ("banner", "check", True), ("quiet", "todo", False), ("quiet", "loud", False),
    (None, "todo", True), (None, "reply", True), (None, "loud", True), (None, "check", False), (None, "info", False),
    (None, None, True)])                                                         # 갈래도 방식도 없는 것은 설정의 시험 알림 — 웹 푸시처럼 울린다
def test_compose_ring_by_mode_then_cls(mode, cls, want):
    assert apppush.compose(_n(mode=mode, cls=cls))["ring"] is want


def test_compose_decision_rings_every_15_minutes(conn):
    assert apppush.compose(_dec())["ring"] is True
    _stand(conn, "wd.dec.8", rang_at=_iso(minutes=14))                            # 다른 이슈의 장이 울렸다
    assert apppush.compose(_dec())["ring"] is False
    conn.execute("UPDATE app_tag SET rang_at=?", (_iso(minutes=16),))
    conn.commit()
    assert apppush.compose(_dec())["ring"] is True
    assert apppush.compose(_dec(mode="quiet"))["ring"] is False


def test_compose_acct_ring():
    def ring(kind, tags=(), mode="sound"):
        return apppush.compose(_n(kind=kind, slot=notify.ACCT_TAG, tags=list(tags), mode=mode))["ring"]
    assert ring("acct_switch_fail") is True and ring("acct_switch_fail", mode="quiet") is True
    assert ring("acct_limit", [notify.ACCT_SOUND_TAG]) is True
    assert ring("acct_limit") is False and ring("acct_switch", [notify.ACCT_SOUND_TAG]) is False


def test_compose_reply_opens_talk():
    assert apppush.compose(_n(cls="reply", url_auto=True))["url"] == "/issues/3/talk"
    assert apppush.compose(_n(cls="reply"))["url"] == "/issues/3"
    assert apppush.compose(_n(cls="todo", url_auto=True))["url"] == "/issues/3"


def test_compose_todo_closes_same_target(conn):
    a, b = _note(conn, "blocked", issue_id=3), _note(conn, "blocked", issue_id=3)
    assert apppush.compose(_n(cls="todo", seq=f"n{b}", slot=f"n{b}"))["close"] == [f"n{a}"]
    assert apppush.compose(_n(cls="info", seq=f"n{b}"))["close"] == []


def test_compose_title_head():
    assert apppush.compose(_n(cls="todo", shaped=False, title="🔔 막혔다"))["title"] == "할 일 · 막혔다"
    assert apppush.compose(_n(cls="info", shaped=False, title="🔔 끝났다"))["title"] == "끝났다"
    assert apppush.compose(_n(cls="todo", title="답 필요 · #3"))["title"] == "답 필요 · #3"
    assert apppush.compose(_n(title=""))["title"] == "관제소"


def test_compose_acts():
    def v(label, url, action="view"):
        return {"action": action, "label": label, "url": url}
    d = apppush.compose(_n(actions=[
        v("같은 곳", f"{BASE}/issues/3"), {**v("재시작", f"{BASE}/op?name=x", "http"), "headers": {"X-Watchdog-Token": "비밀"}},
        v("이상한 것", "javascript:alert(1)"), v("머지", f"{BASE}/merge"), v("", "https://example.com/doc"), v("셋째", f"{BASE}/x")]))
    assert d["acts"] == [{"t": "머지", "u": "/merge"}, {"t": "열기", "u": "https://example.com/doc"}]
    assert "비밀" not in json.dumps(d, ensure_ascii=False)


def test_compose_bad_url_is_blank():
    for u in ("javascript:alert(1)", "//example.com/x", "https://user@example.com/", None, "https://example.com/" + "a" * 2000):
        assert apppush.compose(_n(url=u))["url"] == ""


def test_compose_long_korean():
    d = apppush.compose(_n(body="가" * 2000))
    plain = apppush._plain(d)
    assert 2700 < len(plain) <= apppush.PLAIN_MAX == 2800
    assert d["body"].endswith("가…")
    assert len(apppush.seal(KEY, plain)) <= 3900


def test_compose_worst_case_still_fits(conn):
    """주소·단추·거둘 표지가 다 길어도 상한 안이고, 본문과 갈 곳은 남는다."""
    ids = [_note(conn, "blocked", issue_id=3) for _ in range(25)]
    long = "/%s" % ("a" * 1000)
    d = apppush.compose(_n(cls="todo", seq=f"n{ids[-1]}", title="\"😀" * 200, body="\\\"" * 3000 + "\ud800", url=BASE + long,
                           actions=[{"action": "view", "label": "단추", "url": f"{BASE}{long}{i}"} for i in range(2)]))
    assert len(apppush._plain(d)) <= 2800
    assert d["url"] == long and len(d["body"]) > 50


def _askable(conn):
    """단추를 달 수 있는 결정 하나 → 행."""
    got = tracker.parse_decision("[결정 필요] 어디로 보낼까 — 타워가 바쁘다 · 1) lg 로 — 빠르다 · 2) 타워에 둔다 · 기본값(답 없으면): 1")
    did = tracker.add_decision(conn, _issue(conn), **{k: got[k] for k in ("title", "body", "options", "default_opt", "default_note")})
    return tracker.get_decision(conn, did)


def test_compose_ask(conn):
    row = _askable(conn)
    d = apppush.compose(_dec(row["issue_id"], url=f"{BASE}/decisions?d={row['id']}", body="15분 뒤 기본값으로 확정된다\n→ 결정 카드"))
    assert (d["ask"]["d"], d["ask"]["n"], d["ask"]["o"], d["ask"]["r"]) == (row["id"], row["issue_id"], ["lg 로", "타워에 둔다"], 1)
    assert d["ask"]["bg"] == "15분 뒤 기본값으로 확정된다"
    assert (d["title"], d["body"]) == ("제목", "15분 뒤 기본값으로 확정된다\n→ 결정 카드")                # 옛 앱이 읽는 칸은 그대로다


def test_compose_other_note_has_no_ask(conn):
    url = f"{BASE}/decisions?d={_askable(conn)['id']}"
    assert "ask" not in apppush.compose(_n(url=url))
    assert "ask" not in apppush.compose(_dec(url=f"{BASE}/decisions"))


def test_fit_drops_ask_first(conn):
    row = _askable(conn)
    url = f"{BASE}/decisions?d={row['id']}"
    acts = [{"action": "view", "label": "lg 로", "url": f"{url}&o=1"}]
    full = apppush.compose(_dec(row["issue_id"], url=url, actions=acts))
    assert len(apppush._plain({**full, "body": "가" * 850})) > apppush.PLAIN_MAX and full["ask"]
    d = apppush.compose(_dec(row["issue_id"], url=url, actions=acts, body="가" * 850))
    assert "ask" not in d and d["body"] == "가" * 850 and len(d["acts"]) == 1                    # 빼니 들어가 다른 것은 안 줄었다
    d = apppush.compose(_dec(row["issue_id"], url=url, actions=acts, body="가" * 2000))
    assert "ask" not in d and d["body"].endswith("가…") and len(d["acts"]) == 1
    assert len(apppush._plain(d)) <= apppush.PLAIN_MAX


def test_compose_survives_ask_error(conn, monkeypatch, capfd):
    import phoneanswer
    row = _askable(conn)

    def boom(*a):
        raise RuntimeError("비밀글")
    monkeypatch.setattr(phoneanswer, "ask", boom)
    d = apppush.compose(_dec(row["issue_id"], url=f"{BASE}/decisions?d={row['id']}"))
    assert "ask" not in d and d["title"] == "제목"
    err = capfd.readouterr().err
    assert "RuntimeError" in err and "비밀글" not in err


# ── 보내기 ───────────────────────────────────────────────────────────────────────────────────

def test_send_note_request_and_record(conn, team):
    pid, key = _phone(conn, team.url, "wdn_a")
    assert apppush.send_note(_n(mode="sound")) is True
    (path, body), = team.got
    assert path == "/watchdog/api/app/send" and set(body) == {"permit", "c", "s", "high"}
    assert (body["permit"], body["c"], body["high"]) == ("wdn_a", applink.console_id(conn), True)
    assert json.loads(apppush.unseal(key, body["s"]))["title"] == "제목"
    r = conn.execute("SELECT push_err, push_at FROM app_phone WHERE id=?", (pid,)).fetchone()
    assert r["push_err"] == "" and r["push_at"]
    assert _tags(conn) == {"i5": 0}


def test_tell_goes_to_one_phone_and_rings(conn, team, capfd):
    """폰 하나에만 가는 한 건(이슈 #20790) — 선 장으로 적지 않아 거두기가 다른 폰까지 부르지 않는다."""
    pid, key = _phone(conn, team.url, "wdn_a")
    _phone(conn, team.url, "wdn_b")
    assert apppush.tell(pid, tag="wd.ans.7", title="이미 답한 결정이다", body="7.1 물음\n답: 가", url="/decisions?d=3") is True
    (_path, body), = team.got
    doc = json.loads(apppush.unseal(key, body["s"]))
    assert (body["permit"], body["high"]) == ("wdn_a", True)
    assert {k: doc[k] for k in ("op", "tag", "title", "body", "url", "ring", "acts", "close")} == {
        "op": "note", "tag": "wd.ans.7", "title": "이미 답한 결정이다", "body": "7.1 물음\n답: 가", "url": "/decisions?d=3",
        "ring": True, "acts": [], "close": []}
    assert "ask" not in doc and _tags(conn) == {}
    team.answers["wdn_a"] = (410, {"error": "gone"})
    assert apppush.tell(pid, tag="wd.ans.7", title="물음 글", body="", url="/decisions?d=3") is False
    assert apppush.tell(999, tag="wd.ans.7", title="물음 글", body="", url="/decisions?d=3") is False
    assert "물음 글" not in capfd.readouterr().err


def test_quiet_note_is_not_high(conn, team):
    _phone(conn, team.url, "wdn_a")
    assert apppush.send_note(_n()) is True
    assert team.got[0][1]["high"] is False


def test_two_phones_one_dead(conn, team, capfd):
    _phone(conn, team.url, "wdn_a")
    _phone(conn, team.url, "wdn_b")
    team.answers["wdn_a"] = (410, {"error": "gone", "message": "비밀글"})
    assert apppush.send_note(_n()) is True
    assert _errs(conn) == {"wdn_a": "gone", "wdn_b": ""}
    assert tracker.setting_get(conn, "app.push") == "1"
    team.got.clear()
    assert apppush.send_note(_n()) is True
    assert [b["permit"] for _, b in team.got] == ["wdn_b"]                         # 죽은 폰은 다시 안 부른다
    team.answers["wdn_b"] = (410, {"error": "gone"})
    assert apppush.send_note(_n()) is False
    assert tracker.setting_get(conn, "app.push") == ""
    err = capfd.readouterr().err
    assert "gone" in err and "비밀글" not in err and "wdn_" not in err and "team" not in err


def test_gone_for_an_old_permit_does_not_kill_the_phone(conn, team):
    """보내는 사이 앱이 새 허가증을 올렸으면, 옛 허가증에 온 410 은 그 폰을 죽이지 않는다."""
    pid, _ = _phone(conn, team.url, "wdn_old")

    def renew(h):
        c = tracker.connect()
        try:
            applink.set_push(c, pid, team.url, "wdn_new")
        finally:
            c.close()
        return 410, {"error": "gone"}

    team.answers["wdn_old"] = renew
    assert apppush.send_note(_n()) is False
    assert _errs(conn) == {"wdn_new": ""} and tracker.setting_get(conn, "app.push") == "1"


@pytest.mark.parametrize("answer,word", [
    ((401, {"error": "permit"}), "permit"), ((404, b"<html>not found"), "old_server"), ((413, {"error": "size"}), "size"),
    ((429, {"error": "limit"}), "limit"), ((502, {"error": "push"}), "push"), ((503, {"error": "no_key"}), "no_key"),
    ((502, b"<html>bad gateway"), "net"), ((503, b"<html>"), "net"), ((500, {"error": "x"}), "push")])
def test_error_words(conn, team, answer, word):
    _phone(conn, team.url, "wdn_a")
    team.answers["wdn_a"] = answer
    assert apppush.send_note(_n()) is False
    assert _errs(conn) == {"wdn_a": word}
    assert len(applink.push_targets(conn)) == 1                                     # gone 말고는 대상에 남는다
    assert _tags(conn) == {}                                                        # 502·503 앞단 답은 서버가 받기 전이라 선 장이 없다
    del team.answers["wdn_a"]
    assert apppush.send_note(_n()) is True
    assert _errs(conn) == {"wdn_a": ""}


def test_redirect_is_not_followed(conn, team):
    _phone(conn, team.url, "wdn_a")
    team.answers["wdn_a"] = lambda h: h.reply(302, {}, [("Location", team.url + "/elsewhere")])
    assert apppush.send_note(_n()) is False
    assert len(team.got) == 1 and _errs(conn) == {"wdn_a": "net"} and _tags(conn) == {}


def test_gateway_timeout_may_have_reached_the_phone(conn, team):
    """504 는 앞단이 기다리다 끊은 것이라 서버가 받았을 수 있다 — 선 장을 적는다."""
    _phone(conn, team.url, "wdn_a")
    team.answers["wdn_a"] = (504, b"<html>gateway timeout")
    assert apppush.send_note(_n()) is False
    assert _errs(conn) == {"wdn_a": "net"} and _tags(conn) == {"i5": 0}


def test_refused_connection_is_net(conn, team):
    """닿지도 못한 실패는 사람에게는 `net` 이지만 선 장도 울린 때도 적지 않는다 — 다음 결정 알림은 그대로 울린다."""
    _phone(conn, "http://127.0.0.1:1", "wdn_a")
    assert apppush.send_note(_dec(7)) is False
    assert _errs(conn) == {"wdn_a": "net"}
    assert _tags(conn) == {}
    assert apppush.compose(_dec(8))["ring"] is True


def test_bad_gateway_without_our_word_does_not_stand(conn, team):
    _phone(conn, team.url, "wdn_a")
    team.answers["wdn_a"] = (503, b"<html>maintenance")
    assert apppush.send_note(_dec(7)) is False
    assert _errs(conn) == {"wdn_a": "net"} and _tags(conn) == {}
    assert apppush.compose(_dec(8))["ring"] is True


def test_read_timeout_still_stands_and_rings_once(conn, team, monkeypatch):
    """요청이 나간 뒤의 시한은 받았을 수 있다 — 선 장과 울린 때를 적고 다음 결정 알림은 조용하다."""
    _phone(conn, team.url, "wdn_a")
    monkeypatch.setattr(apppush, "SEND_SEC", 0.5)
    team.answers["wdn_a"] = team.silent
    assert apppush.send_note(_dec(7)) is False
    assert _errs(conn) == {"wdn_a": "net"}
    assert [r["tag"] for r in conn.execute("SELECT tag FROM app_tag WHERE rang_at<>''")] == ["wd.dec.7"]
    assert apppush.compose(_dec(8))["ring"] is False


def test_flush_unreached_keeps_the_sheet(conn, team):
    _phone(conn, "http://127.0.0.1:1", "wdn_a")
    _stand(conn, "n1", closing=1)
    apppush.flush()
    assert _tags(conn) == {"n1": 1} and _errs(conn) == {"wdn_a": "net"}


def test_unreachable_is_bounded(conn, team):
    """답을 안 주는 서버와 조금씩 흘리는 서버가 섞여도 10초 안에 끝난다. 폰마다 차례로 기다리면 세 폰에 15초다."""
    for p in ("wdn_a", "wdn_b", "wdn_c"):
        _phone(conn, team.url, p)
    team.answers.update(wdn_a=team.silent, wdn_b=team.drip, wdn_c=team.silent)
    t = time.monotonic()
    assert apppush.send_note(_n()) is False
    assert time.monotonic() - t < 10
    assert set(_errs(conn).values()) == {"net"}


def test_copy_db_never_sends(conn, monkeypatch):
    _phone(conn, "https://team.example/watchdog", "wdn_a")
    monkeypatch.setattr(apppush, "_post", lambda *a, **k: pytest.fail("사본이 보냈다"))
    monkeypatch.setattr(apppush, "seal", lambda *a: pytest.fail("사본이 잠갔다"))
    assert apppush.teamapi.is_live_db(tracker.DB_PATH) is False
    assert apppush.send_note(_n()) is False
    assert _errs(conn) == {"wdn_a": ""} and _tags(conn) == {}


# ── 표지 파일 — 운영 DB 가 다른 자리·PC 에 놓여도 산 폰을 울리지 않는다 ──────────────────────────

@pytest.fixture
def posts(conn, monkeypatch):
    """운영 자리에 놓인 DB(`LIVE_DB`)와 팀 서버(사외 주소) — 옛 사본 막이는 안 걸리고 보내는 길은 가짜다. 부른 서버 목록을 돌려준다."""
    monkeypatch.setattr(apppush.teamapi, "LIVE_DB", tracker.DB_PATH)
    sent = []
    monkeypatch.setattr(apppush, "_post", lambda server, body, timeout: sent.append((server, body["c"])) or "")
    return sent


def _lose_marker():
    os.remove(applink.marker_path())


def test_marker_equal_sends(conn, posts):
    _phone(conn, TEAM, "wdn_a")
    assert applink.marker_ok(conn)
    assert apppush.send_note(_n()) is True
    assert posts == [(TEAM, applink.console_id(conn))]


def test_db_copied_alone_sends_nothing_and_says_relink(conn, posts):
    """DB 만 다른 PC 에 놓이면 표지 파일이 없다 — 한 건도 안 보내고 폰 행에 `relink`, 선 장도 안 적는다."""
    _phone(conn, TEAM, "wdn_a")
    _lose_marker()
    assert apppush.send_note(_n()) is False
    assert posts == [] and _errs(conn) == {"wdn_a": "relink"} and _tags(conn) == {}
    assert [r["push"] for r in applink.phones(conn)] == ["on"]                # 폰은 그대로 보낼 대상이다 — 다시 이으면 곧 간다


def test_other_consoles_marker_sends_nothing(conn, posts):
    _phone(conn, TEAM, "wdn_a")
    with open(applink.marker_path(), "w", encoding="utf-8") as f:
        f.write("0123456789abcdef\n")
    assert apppush.send_note(_n()) is False
    assert posts == [] and _errs(conn) == {"wdn_a": "relink"}


def test_flush_without_marker_does_not_clear_real_phones(conn, posts):
    """거두기가 산 폰의 알림을 지우는 길이기도 하다 — 표지가 없으면 거두기도 안 보내고 거둘 표지는 그대로 남는다."""
    _phone(conn, TEAM, "wdn_a")
    _stand(conn, "n1", closing=1)
    _lose_marker()
    apppush.flush()
    assert posts == [] and _tags(conn) == {"n1": 1} and _errs(conn) == {"wdn_a": "relink"}


def test_linking_again_rewrites_the_marker_and_sends(conn, posts):
    pid, _ = _phone(conn, TEAM, "wdn_a")
    _lose_marker()
    assert apppush.send_note(_n()) is False and posts == []
    applink.set_push(conn, pid, TEAM, "wdn_a2")                                # 앱이 다시 로그인했다
    assert _errs(conn) == {"wdn_a2": ""}
    assert apppush.send_note(_n()) is True
    assert posts == [(TEAM, applink.console_id(conn))]


def test_loopback_server_sends_without_a_marker(conn, team, monkeypatch):
    """루프백 시험 서버는 표지 파일이 없어도 보낸다(옛 사본 막이와 같은 면제)."""
    monkeypatch.setattr(apppush.teamapi, "LIVE_DB", tracker.DB_PATH)
    _phone(conn, team.url, "wdn_a")
    _lose_marker()
    assert apppush.send_note(_n()) is True
    assert len(team.got) == 1 and team.got[0][0].endswith(apppush.SEND_PATH) and _errs(conn) == {"wdn_a": ""}


def test_mixed_phones_only_the_loopback_one_sends(conn, team, monkeypatch):
    monkeypatch.setattr(apppush.teamapi, "LIVE_DB", tracker.DB_PATH)
    monkeypatch.setattr(apppush, "_post", lambda server, body, timeout: pytest.fail("표지 없는 사외 폰에 보냈다") if server == TEAM
                        else _real_post(server, body, timeout))
    _phone(conn, TEAM, "wdn_a")
    _phone(conn, team.url, "wdn_b")
    _lose_marker()
    apppush.send_note(_n())
    assert len(team.got) == 1 and _errs(conn) == {"wdn_a": "relink", "wdn_b": ""}


def _permits(monkeypatch):
    """허가증 길로 나간 허가증 목록 — 팀 서버는 사외 주소(루프백 아님)고 길은 가짜다."""
    sent = []
    monkeypatch.setattr(apppush, "_post", lambda server, body, timeout: sent.append(body["permit"]) or "")
    return sent


def test_a_phone_linked_on_a_copied_db_does_not_wake_the_copied_phones(conn, monkeypatch):
    """운영 DB 를 복사해 새 뿌리에 띄우고 폰 하나를 새로 이으면 표지가 쓰인다 — 복사된 폰은 앱을 다시 열기 전까지 안 울린다(허가증 길)."""
    monkeypatch.setattr(apppush.teamapi, "LIVE_DB", tracker.DB_PATH)
    sent = _permits(monkeypatch)
    old, _ = _phone(conn, TEAM, "wdn_old")
    _lose_marker()                                                              # 새 뿌리에는 표지가 없다
    new, _ = _phone(conn, TEAM, "wdn_new")
    assert applink.marker_ok(conn)
    assert apppush.send_note(_n()) is True
    assert sent == ["wdn_new"] and _errs(conn) == {"wdn_old": "held", "wdn_new": ""}
    applink.set_push(conn, old, TEAM, "wdn_old")                               # 옛 폰이 앱을 열면 돌아온다
    assert apppush.send_note(_n(seq="n6", slot="i6")) is True
    assert sorted(sent[1:]) == ["wdn_new", "wdn_old"] and _errs(conn) == {"wdn_old": "", "wdn_new": ""}


def test_loopback_exemption_still_sends_to_a_held_phone(conn, team, monkeypatch):
    """루프백 시험 서버의 면제는 그대로다 — 붙든 폰도 허가증 길이 루프백이면 간다."""
    monkeypatch.setattr(apppush.teamapi, "LIVE_DB", tracker.DB_PATH)
    _phone(conn, team.url, "wdn_old")
    _lose_marker()
    _phone(conn, team.url, "wdn_new")
    assert apppush.send_note(_n()) is True
    assert sorted(b["permit"] for _, b in team.got) == ["wdn_new", "wdn_old"]
    assert _errs(conn) == {"wdn_old": "held", "wdn_new": ""}                  # 붙든 행은 폰이 앱을 열어야 풀린다


def test_flush_does_not_clear_through_a_held_phone(conn, posts):
    """거두기도 같다 — 붙든 폰으로는 거두기가 안 나가고 거둘 표지는 남는다."""
    _phone(conn, TEAM, "wdn_old")
    _lose_marker()
    _phone(conn, TEAM, "wdn_new")
    _stand(conn, "n1", closing=1)
    apppush.flush()
    assert posts == [(TEAM, applink.console_id(conn))] and _errs(conn) == {"wdn_old": "held", "wdn_new": ""}


# ── 직접 보내기 — 이 관제소에 Firebase 키가 있을 때(판 2 Task 3) ───────────────────────────────

class _Own:
    """가짜 `fcm.Sender`. `answers[폰 주소]` 는 오류 낱말, `FcmError`, 또는 시한을 받는 함수다. 정하지 않으면 받는다."""

    def __init__(self):
        self.key, self.answers, self.got = True, {}, []

    def ready(self):
        return self.key

    def send(self, addr, data, *, high, ttl=86400, timeout=None):
        if not self.key:
            raise fcm.FcmError("no_key")
        self.got.append((addr, data, high, timeout))
        ans = self.answers.get(addr)
        if callable(ans):
            ans = ans(timeout)
        if ans:
            raise ans if isinstance(ans, Exception) else fcm.FcmError(ans)


@pytest.fixture
def own(conn, monkeypatch):
    """키가 있는 운영 콘솔 — DB 는 운영 자리에 있고 `WATCHDOG_FIREBASE_KEY` 는 안 줬다."""
    o = _Own()
    monkeypatch.setattr(applink, "SENDER", o)
    monkeypatch.setattr(apppush.teamapi, "LIVE_DB", tracker.DB_PATH)
    monkeypatch.delenv("WATCHDOG_FIREBASE_KEY")
    return o


def _err(conn, pid):
    return conn.execute("SELECT push_err FROM app_phone WHERE id=?", (pid,)).fetchone()[0]


def _why(conn, pid):
    return app_view.push_text(next(p for p in applink.phones(conn) if p["id"] == pid))


def test_own_key_sends_direct(conn, team, own, capfd):
    pid, key = _phone(conn, team.url, "wdn_a", "addr-a")
    assert apppush.send_note(_n(mode="sound")) is True
    (addr, data, high, timeout), = own.got
    assert team.got == [] and addr == "addr-a" and high is True and 0 < timeout <= apppush.SEND_SEC
    assert set(data) == {"c", "s"} and data["c"] == applink.console_id(conn)        # 팀 서버가 Firebase 로 보내는 꼴과 같다
    assert json.loads(apppush.unseal(key, data["s"]))["title"] == "제목"
    assert _err(conn, pid) == "" and _tags(conn) == {"i5": 0}
    assert conn.execute("SELECT push_at FROM app_phone").fetchone()[0]
    apppush.clear("i5")
    apppush.flush()
    assert json.loads(apppush.unseal(key, own.got[1][1]["s"]))["op"] == "clear" and own.got[1][2] is False
    assert _tags(conn) == {} and team.got == [] and "addr-a" not in capfd.readouterr().err


@pytest.mark.parametrize("word", ["no_key", "key", "push", "limit"])
def test_falls_back_to_permit(conn, team, own, capfd, word):
    pid, key = _phone(conn, team.url, "wdn_a", "addr-a")
    own.answers["addr-a"] = word
    assert apppush.send_note(_n(mode="sound")) is True
    assert len(own.got) == 1 and [b["permit"] for _, b in team.got] == ["wdn_a"]
    assert team.got[0][1]["high"] is True and json.loads(apppush.unseal(key, team.got[0][1]["s"]))["title"] == "제목"
    direct = own.got[0][1]
    assert team.got[0][1]["c"] == direct["c"] and team.got[0][1]["s"] == direct["s"]        # 허가증 길도 같은 장(같은 잠근 글·같은 이름표)을 보낸다
    assert _err(conn, pid) == "" and _tags(conn) == {"i5": 0}
    err = capfd.readouterr().err
    assert word in err and "addr-a" not in err and "wdn_a" not in err                  # 제 키가 듣지 않는 것은 로그에 남는다


# 직접 길 {성공, 폰이 죽었다, 이 관제소의 사정으로 졌다, 졌지만 폰에 갔을 수 있다} × 허가증 길 {성공, 죽었다, 서버 오류, 답 없음, 허가증 없는 폰}.
# 두 길이 아는 폰 주소가 다를 수 있다(앱이 팀 서버와 이 관제소에 따로 알린다) — 한 길의 `gone` 만으로 산 폰을 죽이지 않는다.
_DIRECT = {"ok": None, "gone": "gone", "limit": "limit", "maybe": fcm.FcmError("push", maybe=True)}
_PERMIT = {"ok": OK, "gone": (410, {"error": "gone"}), "push": (502, {"error": "push"}), "net": (504, b"<html>"), "none": None}
_EXPECT = {
    ("ok", "ok"): "", ("ok", "gone"): "", ("ok", "push"): "", ("ok", "net"): "", ("ok", "none"): "",
    ("gone", "ok"): "", ("gone", "gone"): "gone", ("gone", "push"): "push", ("gone", "net"): "net", ("gone", "none"): "gone",
    ("limit", "ok"): "", ("limit", "gone"): "limit", ("limit", "push"): "limit", ("limit", "net"): "net", ("limit", "none"): "limit",
    ("maybe", "ok"): "", ("maybe", "gone"): "net", ("maybe", "push"): "net", ("maybe", "net"): "net", ("maybe", "none"): "net",
}


@pytest.mark.parametrize("way,permit", list(_EXPECT))
def test_route_matrix(conn, team, own, way, permit):
    """폰은 모든 길이 `gone` 일 때만 죽는다. 한 길만 `gone` 이면 다른 길의 결과가 남고, 폰은 다음 알림도 받는다."""
    pid, _ = _phone(conn, team.url if _PERMIT[permit] else "", "wdn_a" if _PERMIT[permit] else "", "addr-a")
    own.answers["addr-a"] = _DIRECT[way]
    if _PERMIT[permit]:
        team.answers["wdn_a"] = _PERMIT[permit]
    word = _EXPECT[(way, permit)]
    assert apppush.send_note(_n()) is (word == "")
    assert _err(conn, pid) == word
    assert (way == "ok" or permit == "none") == (team.got == [])                # 직접 길이 되면 허가증 길은 안 건드린다
    assert _tags(conn) == ({"i5": 0} if word in ("", "net") else {})
    assert (tracker.setting_get(conn, "app.push") == "") == (word == "gone")
    if word != "gone":                                                         # 다음 알림도 이 폰에 나간다
        before, by_team = len(own.got), len(team.got)
        apppush.send_note(_n(seq="n6", slot="i6"))
        assert len(own.got) == before + (way != "gone")                         # 죽었다고 들은 주소로는 다시 안 건다
        assert way != "gone" or len(team.got) == by_team + 1
    addr = conn.execute("SELECT addr FROM app_phone").fetchone()[0]
    assert addr == (fcm.dead_mark("addr-a") if way == "gone" else "addr-a")     # 직접 길의 `gone` 은 허가증 길의 답과 상관없이 남는다


def test_direct_gone_permit_alive_delivers_by_permit(conn, team, own, capfd):
    pid, key = _phone(conn, team.url, "wdn_a", "addr-a")
    own.answers["addr-a"] = "gone"
    assert apppush.send_note(_n()) is True
    assert [b["permit"] for _, b in team.got] == ["wdn_a"] and json.loads(apppush.unseal(key, team.got[0][1]["s"]))["title"] == "제목"
    assert _err(conn, pid) == "" and len(applink.push_targets(conn)) == 1 and tracker.setting_get(conn, "app.push") == "1"
    err = capfd.readouterr().err
    assert "addr-a" not in err and "wdn_a" not in err


@pytest.mark.parametrize("word", ["no_key", "key", "push", "limit"])
def test_no_permit_keeps_word(conn, team, own, word):
    pid, _ = _phone(conn, addr="addr-a")
    own.answers["addr-a"] = word
    assert apppush.send_note(_n()) is False
    assert _err(conn, pid) == word and team.got == [] and _tags(conn) == {}
    assert len(applink.push_targets(conn)) == 1


@pytest.mark.parametrize("answer,word", [
    ((410, {"error": "gone"}), "limit"), ((504, b"<html>"), "net"), ((503, {"error": "no_key"}), "limit"), ((401, {}), "limit")])
def test_both_routes_fail(conn, team, own, answer, word):
    """둘 다 지면 이 관제소의 길인 직접 길의 까닭을 적는다. 「받았을 수 있다」(`net`)는 나중 길의 것도 살린다. 허가증 길의 `gone` 은 폰이 죽었다는
    뜻이 아니다 — 직접 길의 폰 주소는 그와 다를 수 있다."""
    pid, _ = _phone(conn, team.url, "wdn_a", "addr-a")
    own.answers["addr-a"], team.answers["wdn_a"] = "limit", answer
    assert apppush.send_note(_n()) is False
    assert _err(conn, pid) == word and _tags(conn) == ({"i5": 0} if word == "net" else {})


def test_lost_direct_answer_still_stands(conn, team, own):
    """직접 길이 답만 못 읽었으면 폰에 떴을 수 있다 — 물러선 길이 져도 선 장과 울린 때를 적는다(안 적으면 아무도 안 거둔다)."""
    pid, _ = _phone(conn, team.url, "wdn_a", "addr-a")
    own.answers["addr-a"] = fcm.FcmError("push", maybe=True)
    team.answers["wdn_a"] = (401, {"error": "permit"})
    assert apppush.send_note(_dec(7)) is False
    assert _err(conn, pid) == "net" and _tags(conn) == {"wd.dec.7": 0} and apppush.compose(_dec(8))["ring"] is False


def test_unexpected_sender_error_is_not_printed(conn, team, own, capfd):
    pid, _ = _phone(conn, addr="addr-secret")
    own.answers["addr-secret"] = RuntimeError("addr-secret")
    assert apppush.send_note(_n()) is False
    assert _err(conn, pid) == "net" and "addr-secret" not in capfd.readouterr().err


def test_key_gone_addr_only(conn, team, own):
    pid, _ = _phone(conn, addr="addr-a")
    own.key = False
    assert apppush.send_note(_n()) is False
    assert _err(conn, pid) == "no_key"
    status, why = _why(conn, pid)
    assert status == "알림이 안 온다" and "이 PC 의 Firebase 키가 없어졌다" in why
    own.key = True
    assert "이 PC 의 Firebase 키가 없어졌다" not in _why(conn, pid)[1]                   # 키가 돌아왔다 — 다음 알림을 기다린다
    assert apppush.send_note(_n()) is True
    assert _err(conn, pid) == "" and _why(conn, pid) == ("알림이 온다", "")


def test_no_key_with_permit_goes_by_permit_without_error(conn, team, own, capfd):
    pid, _ = _phone(conn, team.url, "wdn_a", "addr-a")
    own.key = False
    capfd.readouterr()
    assert apppush.send_note(_n()) is True
    assert own.got == [] and len(team.got) == 1 and _err(conn, pid) == "" and "[app]" not in capfd.readouterr().err


def test_broken_key_file_with_the_real_sender(conn, team, own, monkeypatch, tmp_path):
    """진짜 `fcm.Sender` 와 깨진 키 파일 — 허가증이 있으면 그 길로 가고, 없으면 까닭이 키라고 말한다. 네트워크 앞에서 멈춘다."""
    bad = tmp_path / "bad-key.json"
    bad.write_text("{")
    monkeypatch.setattr(applink, "SENDER", fcm.Sender(str(bad), urlopen=lambda *a, **k: pytest.fail("깨진 키로 나갔다")))
    both, _ = _phone(conn, team.url, "wdn_a", "addr-a")
    only, _ = _phone(conn, addr="addr-b")
    assert apppush.send_note(_n()) is True
    assert [b["permit"] for _, b in team.got] == ["wdn_a"]
    assert _err(conn, both) == "" and _err(conn, only) == "key"
    assert _why(conn, only) == ("알림이 안 온다", app_view.WHY["key"])


def _copy(monkeypatch, tmp_path):
    """이 DB 가 운영 자리의 것이 아니게 한다. 상태 뿌리에는 제 DB 가 없다."""
    live = tmp_path / "root" / "tracker.db"
    monkeypatch.setattr(apppush.teamapi, "LIVE_DB", str(live))
    return live


def test_copy_db_never_sends_direct(conn, own, monkeypatch, tmp_path, capfd):
    """키 파일까지 있는 PC 에 뜬 사본 콘솔 — 표지가 같아도 말없이 건너뛴다."""
    _copy(monkeypatch, tmp_path)
    monkeypatch.setattr(apppush, "seal", lambda *a: pytest.fail("사본이 잠갔다"))
    a, _ = _phone(conn, addr="addr-a")
    b, _ = _phone(conn, TEAM, "wdn_b", "addr-b")
    _stand(conn, "n1", closing=1)
    assert applink.marker_ok(conn)
    capfd.readouterr()
    for env in (None, ""):                                                            # 빈 값은 안 준 것이다
        if env is not None:
            monkeypatch.setenv("WATCHDOG_FIREBASE_KEY", env)
        assert apppush.send_note(_n()) is False
        apppush.flush()
    assert own.got == [] and _err(conn, a) == _err(conn, b) == "" and _tags(conn) == {"n1": 1}
    assert "[app]" not in capfd.readouterr().err


def test_copy_db_with_a_loopback_team_still_uses_the_permit(conn, team, own, monkeypatch, tmp_path):
    _copy(monkeypatch, tmp_path)
    _phone(conn, team.url, "wdn_a", "addr-a")
    assert apppush.send_note(_n()) is True
    assert own.got == [] and len(team.got) == 1


def test_marker_mismatch_relinks_direct(conn, own):
    pid, _ = _phone(conn, addr="addr-a")
    both, _ = _phone(conn, TEAM, "wdn_b", "addr-b")
    _stand(conn, "n1", closing=1)
    _lose_marker()
    assert apppush.send_note(_n()) is False
    apppush.flush()
    assert own.got == [] and _err(conn, pid) == _err(conn, both) == "relink" and _tags(conn) == {"n1": 1}
    assert _why(conn, pid) == ("알림이 안 온다", app_view.WHY["relink"])
    applink.set_push(conn, pid, addr="addr-a")                                         # 앱이 다시 닿았다
    assert apppush.send_note(_n()) is True


def test_env_key_allows_copy_with_marker(conn, own, monkeypatch, tmp_path):
    _copy(monkeypatch, tmp_path)
    monkeypatch.setenv("WATCHDOG_FIREBASE_KEY", str(tmp_path / "k.json"))
    pid, _ = _phone(conn, addr="addr-a")
    assert apppush.send_note(_n()) is True and [g[0] for g in own.got] == ["addr-a"]
    own.got.clear()
    _lose_marker()                                                                    # 운영 DB 를 베껴 새 뿌리에 놓은 것 — 표지가 없다
    assert apppush.send_note(_n()) is False
    assert own.got == [] and _err(conn, pid) == "relink"


def test_env_key_does_not_borrow_the_live_consoles_marker(conn, own, monkeypatch, tmp_path):
    """DB 자리만 바꿔 운영 상태 뿌리를 그대로 쓰는 사본 — 표지 파일은 산 콘솔의 것이고 베낀 DB 라 이름표도 같다. 그래도 산 폰을 안 울린다."""
    live = _copy(monkeypatch, tmp_path)
    live.parent.mkdir()
    live.write_bytes(b"")                                                             # 그 뿌리의 주인인 DB 가 따로 있다
    monkeypatch.setenv("WATCHDOG_FIREBASE_KEY", str(tmp_path / "k.json"))
    pid, _ = _phone(conn, addr="addr-a")
    _stand(conn, "n1", closing=1)
    assert applink.marker_ok(conn)
    assert apppush.send_note(_n()) is False
    apppush.flush()
    assert own.got == [] and _err(conn, pid) == "relink" and _tags(conn) == {"n1": 1}


def _hang(maybe):
    def wait(timeout):
        time.sleep(timeout)
        return fcm.FcmError("push", maybe=maybe)
    return wait


def test_deadline_covers_both_routes(conn, team, own):
    """직접 길도 팀 서버도 답이 없다 — 둘을 합쳐 폰 하나의 시한 안이다."""
    pid, _ = _phone(conn, team.url, "wdn_a", "addr-a")
    own.answers["addr-a"], team.answers["wdn_a"] = _hang(True), team.silent
    t = time.monotonic()
    assert apppush.send_note(_n()) is False
    assert time.monotonic() - t < apppush.SEND_SEC + 0.5
    assert _err(conn, pid) == "net" and len(team.got) == 1


def test_silent_firebase_leaves_time_for_the_permit(conn, team, own, monkeypatch):
    """Firebase 로 가는 길이 막힌 망(버려지는 연결)이어도 허가증 길이 산다 — 직접 길이 시한을 다 쓰면 알림이 늘 빠진다. 허가증이 없으면 다 쓴다."""
    monkeypatch.setattr(apppush, "SEND_SEC", 1.5)
    pid, _ = _phone(conn, team.url, "wdn_a", "addr-a")
    _phone(conn, addr="addr-b")
    own.answers["addr-a"] = _hang(False)
    assert apppush.send_note(_n()) is True
    assert len(team.got) == 1 and _err(conn, pid) == ""
    left = {g[0]: g[3] for g in own.got}
    assert left["addr-a"] <= 0.9 and left["addr-b"] > 1.2


def test_sender_that_ignores_its_timeout_is_cut(conn, team, own, monkeypatch):
    monkeypatch.setattr(apppush, "SEND_SEC", 0.5)
    pid, _ = _phone(conn, team.url, "wdn_a", "addr-a")
    own.answers["addr-a"] = lambda timeout: team.release.wait(3) and None
    t = time.monotonic()
    assert apppush.send_note(_n()) is False
    assert time.monotonic() - t < 1.5 and _err(conn, pid) == "net" and _tags(conn) == {"i5": 0}


def test_two_phones_mixed_routes(conn, team, own):
    a, ka = _phone(conn, team.url, "wdn_a", "addr-a")
    b, kb = _phone(conn, team.url, "wdn_b")
    team.answers["wdn_b"] = (410, {"error": "gone"})
    assert apppush.send_note(_n()) is True
    assert [g[0] for g in own.got] == ["addr-a"] and [x["permit"] for _, x in team.got] == ["wdn_b"]
    assert apppush.unseal(ka, own.got[0][1]["s"]) == apppush.unseal(kb, team.got[0][1]["s"])
    assert (_err(conn, a), _err(conn, b)) == ("", "gone")


def test_late_direct_gone_does_not_kill_a_renewed_phone(conn, own):
    pid, _ = _phone(conn, addr="addr-old")

    def renew(timeout):
        c = tracker.connect()
        try:
            applink.set_push(c, pid, addr="addr-new")
        finally:
            c.close()
        return "gone"

    own.answers["addr-old"] = renew
    assert apppush.send_note(_n()) is False
    assert _err(conn, pid) == "" and tracker.setting_get(conn, "app.push") == "1"
    assert conn.execute("SELECT addr FROM app_phone").fetchone()[0] == "addr-new"


def test_dead_direct_addr_is_told_even_when_the_permit_road_broke(conn, team, own):
    """직접 길이 `gone`, 허가증 길은 다른 까닭으로 졌다 — 폰 행의 낱말은 그 까닭이어도 앱은 주소가 죽었다고 듣고, 새 주소를 알리면 온다."""
    pid, _ = _phone(conn, team.url, "wdn_a", "addr-a")
    own.answers["addr-a"], team.answers["wdn_a"] = "gone", (503, {"error": "no_key"})
    assert apppush.send_note(_n()) is False and _err(conn, pid) == "no_key"
    assert applink.set_push(conn, pid, team.url, "wdn_a", "addr-a", renew=True) is True
    assert applink.set_push(conn, pid, team.url, "wdn_a", "addr-b", renew=True) is False
    assert apppush.send_note(_n(seq="n6", slot="i6")) is True and own.got[-1][0] == "addr-b"


def test_no_phone_is_false(conn):
    assert apppush.send_note(_n()) is False


def test_record_failure_does_not_hide_a_sent_note(conn, team, monkeypatch, capfd):
    """폰에 갔는데 결과를 못 적었다고 「못 보냈다」가 되면 같은 알림이 또 나간다."""
    _phone(conn, team.url, "wdn_a")

    def locked(*a):
        raise tracker.sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(applink, "push_results", locked)
    assert apppush.send_note(_n()) is True
    assert "OperationalError" in capfd.readouterr().err


def test_late_answer_is_recorded(conn, team, monkeypatch):
    """서버가 받아 놓고 답만 늦으면 폰에는 떠 있다 — 못 보냈다고 하되 선 장과 울린 때는 적어, 거두기와 울림 간격이 선다."""
    _, key = _phone(conn, team.url, "wdn_a")
    monkeypatch.setattr(apppush, "SEND_SEC", 0.5)
    _decision(conn, 7)
    a, b = _note(conn, "blocked", issue_id=3), _note(conn, "blocked", issue_id=3)
    _stand(conn, f"n{a}")
    team.answers["wdn_a"] = team.silent
    assert apppush.send_note(_dec(7)) is False
    assert apppush.send_note(_n(cls="todo", seq=f"n{b}", slot=f"n{b}")) is False
    assert _errs(conn) == {"wdn_a": "net"}
    assert _tags(conn) == {"wd.dec.7": 0, f"n{a}": 0, f"n{b}": 0}                   # 앞 장은 갔는지 몰라 그대로 둔다
    assert apppush.compose(_dec(8))["ring"] is False
    phone = _Screen(key)
    phone.feed(*team.got)
    team.got.clear()
    team.answers.clear()
    conn.execute("UPDATE issue_decision SET state='answered'")
    conn.commit()
    apppush.clear(f"n{b}")
    apppush.flush()
    assert phone.feed(*team.got) == {}


def test_quiet_late_answer_has_no_ring_time(conn, team, monkeypatch):
    _phone(conn, team.url, "wdn_a")
    monkeypatch.setattr(apppush, "SEND_SEC", 0.5)
    team.answers["wdn_a"] = team.silent
    assert apppush.send_note(_dec(7, mode="quiet")) is False
    assert [tuple(r) for r in conn.execute("SELECT tag, rang_at FROM app_tag")] == [("wd.dec.7", "")]


def test_settings_test_note_rings(conn, team, monkeypatch):
    """설정의 「시험 보내기」가 만드는 진짜 note — 소리까지 닿는지 재는 자리다."""
    _, key = _phone(conn, team.url, "wdn_a")
    monkeypatch.setattr(notify, "_dispatch", apppush.send_note)
    assert notify.send_test(conn=conn) == (True, "")
    body = team.got[0][1]
    assert body["high"] is True and json.loads(apppush.unseal(key, body["s"]))["ring"] is True


def test_record_is_the_notes_own_time(conn, team):
    """적는 때는 보낸 뒤가 아니라 글에 실린 때다 — 보내는 사이 사람이 연 대화의 답 카드도 거둬진다."""
    _, key = _phone(conn, team.url, "wdn_a")
    iid = _issue(conn)

    def opened(h):
        c = tracker.connect()
        try:
            time.sleep(1.1)                                                         # `created` 가 초 단위라 한 초를 넘긴다
            _chat(c, iid, _iso())
        finally:
            c.close()
        return OK

    team.answers["wdn_a"] = opened
    assert apppush.send_note(_n(cls="reply", mode="sound", slot=f"wd.talk.{iid}")) is True
    doc = json.loads(apppush.unseal(key, team.got[0][1]["s"]))
    assert tuple(conn.execute("SELECT at, rang_at FROM app_tag").fetchone()) == (doc["at"], doc["at"])
    team.answers.clear()
    apppush.flush()
    assert _Screen(key).feed(*team.got) == {} and _tags(conn) == {}


@pytest.mark.parametrize("act", ["send", "flush"])
def test_locked_db_is_waited_for_once(conn, team, monkeypatch, capfd, act):
    """보낸 뒤의 적기는 한 트랜잭션이다 — 잠긴 DB 를 결과와 장으로 두 번 기다리지 않는다."""
    _phone(conn, team.url, "wdn_a")
    _stand(conn, "n1", closing=1)
    real, waits = tracker.connect, []

    def quick(*a, **kw):
        c = real(*a, **kw)
        c.execute("PRAGMA busy_timeout=100")
        if locker.in_transaction:
            waits.append(1)
        return c

    locker = tracker.sqlite3.connect(tracker.DB_PATH, check_same_thread=False)

    def lock(h):
        locker.execute("BEGIN IMMEDIATE")
        return OK

    team.answers["wdn_a"] = lock
    monkeypatch.setattr(tracker, "connect", quick)
    try:
        assert apppush.send_note(_n()) is True if act == "send" else apppush.flush() is None
    finally:
        locker.rollback()
        locker.close()
    assert len(waits) == 1 and capfd.readouterr().err.count("OperationalError") == 1


def test_no_private_names_of_neighbours():
    tree = ast.parse(pathlib.Path(apppush.__file__).read_text(encoding="utf-8"))
    used = {f"{n.value.id}.{n.attr}" for n in ast.walk(tree)
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in ("applink", "teamapi")}
    assert used and not [u for u in used if "._" in u]


def test_replaced_sheets_are_forgotten_only_when_every_phone_got_it(conn, team):
    _phone(conn, team.url, "wdn_a")
    _phone(conn, team.url, "wdn_b")
    a, b, c = (_note(conn, "blocked", issue_id=3) for _ in range(3))
    _stand(conn, f"n{a}")
    assert apppush.send_note(_n(cls="todo", seq=f"n{b}", slot=f"n{b}")) is True
    assert _tags(conn) == {f"n{b}": 0}
    team.answers["wdn_b"] = (429, {"error": "limit"})
    assert apppush.send_note(_n(cls="todo", seq=f"n{c}", slot=f"n{c}")) is True
    assert _tags(conn) == {f"n{b}": 1, f"n{c}": 0}                                  # 못 받은 폰의 앞 장은 거두기가 치운다


# ── 거두기 ───────────────────────────────────────────────────────────────────────────────────

def test_clear_batches(conn, team):
    _, key = _phone(conn, team.url, "wdn_a")
    _stand(conn, *[f"n{i}" for i in range(1, 131)])
    for i in range(1, 121):
        assert apppush.clear(f"n{i}") is True
    assert apppush.clear("n999") is True and apppush.clear("이상한 것") is True       # 보낸 적 없는 표지는 안 적는다
    assert sum(_tags(conn).values()) == 120 and len(_tags(conn)) == 130
    team.answers["wdn_a"] = (429, {"error": "limit"})
    apppush.clear.flush()
    assert sum(_tags(conn).values()) == 120                                         # 실패하면 남는다
    team.answers.clear()
    team.got.clear()
    apppush.flush()
    (_, body), = team.got
    doc = json.loads(apppush.unseal(key, body["s"]))
    assert body["high"] is False and set(doc) == {"v", "op", "close", "dec", "dec_at"} and doc["op"] == "clear" and len(doc["close"]) == 100
    assert sum(_tags(conn).values()) == 20
    apppush.flush()
    assert _tags(conn) == {f"n{i}": 0 for i in range(121, 131)}
    team.got.clear()
    apppush.flush()
    assert team.got == []                                                           # 거둘 것이 없으면 안 보낸다


def test_clear_long_tags_fit(conn, team):
    _, key = _phone(conn, team.url, "wdn_a")
    _stand(conn, *[f"wd.talk.{10 ** 17 + i}" for i in range(100)], closing=1)
    apppush.flush()
    apppush.flush()
    sent = [apppush.unseal(key, b["s"]) for _, b in team.got]
    assert len(sent) == 2 and all(len(p) <= 2800 for p in sent)
    assert sum(len(json.loads(p)["close"]) for p in sent) == 100
    assert _tags(conn) == {}


def test_flush_closes_answered_decision_and_read_talk(conn, team):
    _, key = _phone(conn, team.url, "wdn_a")
    _decision(conn, 7, state="answered")
    _decision(conn, 8)
    read, unread = _issue(conn), _issue(conn)
    stood = _iso(minutes=30)
    _stand(conn, "wd.dec.7", "wd.dec.8", f"wd.talk.{read}", f"wd.talk.{unread}", at=stood)
    _chat(conn, read, _iso(minutes=10))
    apppush.flush()
    doc = json.loads(apppush.unseal(key, team.got[0][1]["s"]))
    at = _ms(stood)
    assert sorted(doc["close"]) == sorted([["wd.dec.7", at], [f"wd.talk.{read}", at]])      # 다시 쓰는 표지는 때와 함께(밀리초 없는 옛 값도 읽는다)
    assert _tags(conn) == {"wd.dec.8": 0, f"wd.talk.{unread}": 0}


def test_closed_decision_keeps_its_ring_time(conn, team):
    """답해서 거둔 결정 장의 울린 때도 15분 간격에 든다 — 답하자마자 온 다음 결정이 또 울리지 않는다."""
    _phone(conn, team.url, "wdn_a")
    _decision(conn, 7)
    assert apppush.send_note(_dec(7)) is True
    conn.execute("UPDATE issue_decision SET state='answered'")
    conn.commit()
    apppush.flush()
    assert len(team.got) == 2
    apppush.flush()
    assert len(team.got) == 2                                                       # 거둔 장을 또 거두지 않는다
    assert apppush.compose(_dec(8))["ring"] is False
    conn.execute("UPDATE app_tag SET rang_at=?", (_iso(minutes=16),))
    conn.commit()
    apppush.flush()
    assert _tags(conn) == {} and apppush.compose(_dec(8))["ring"] is True


def test_quiet_replacement_keeps_ring_time(conn, team):
    _phone(conn, team.url, "wdn_a")
    rang = _iso(minutes=5)
    _stand(conn, "wd.dec.7", at=rang, rang_at=rang, closing=1)
    assert apppush.send_note(_dec(7)) is True
    r = conn.execute("SELECT * FROM app_tag").fetchone()
    assert r["rang_at"] == rang and r["closing"] == 0 and r["at"] > rang             # 다시 선 장이다


def test_flush_keeps_a_sheet_resent_meanwhile(conn, team):
    """거두기를 보내는 사이 같은 표지로 새 장이 나갔으면 그 행은 남는다."""
    _phone(conn, team.url, "wdn_a")
    _stand(conn, "wd.dec.7", at=_iso(minutes=1), closing=1)

    def again(h):
        c = tracker.connect()
        try:
            apppush._stood(c, "wd.dec.7", _iso(), False)
            c.commit()
        finally:
            c.close()
        return OK

    team.answers["wdn_a"] = again
    apppush.flush()
    assert _tags(conn) == {"wd.dec.7": 0}


def test_clear_during_a_send_keeps_the_new_card(conn, team, monkeypatch):
    """새 결정 장이 폰에 갔는데 아직 못 적은 사이에 앞 장의 거두기가 나가도, 폰에는 새 장이 남는다."""
    _, key = _phone(conn, team.url, "wdn_a")
    _decision(conn, 7)
    phone = _Screen(key)
    assert apppush.send_note(_dec(7, title="첫 결정")) is True
    conn.execute("UPDATE issue_decision SET state='answered'")
    conn.commit()
    first_at = conn.execute("SELECT at FROM app_tag").fetchone()[0]
    assert apppush.clear("wd.dec.7") is True                                        # 거둘 차례
    _decision(conn, 7)
    real = apppush._stood

    def late(c, *a):
        c.rollback()                                                                # 적기 직전에 다른 프로세스의 쓸기가 돈다
        monkeypatch.setattr(apppush, "_stood", real)
        apppush.flush()
        return real(c, *a)

    monkeypatch.setattr(apppush, "_stood", late)
    assert apppush.send_note(_dec(7, title="둘째 결정")) is True
    assert [json.loads(apppush.unseal(key, b["s"]))["op"] for _, b in team.got] == ["note", "note", "clear"]
    assert json.loads(apppush.unseal(key, team.got[2][1]["s"]))["close"] == [["wd.dec.7", _ms(first_at)]]
    assert phone.feed(*team.got) == {"wd.dec.7": "둘째 결정"}
    assert _tags(conn) == {"wd.dec.7": 0}                                           # 둘째 장은 여전히 거둘 수 있다
    conn.execute("UPDATE issue_decision SET state='answered'")
    conn.commit()
    team.got.clear()
    apppush.flush()
    assert phone.feed(*team.got) == {}


def test_late_clear_keeps_the_new_card(conn, team):
    """도즈에서 거두기가 새 장보다 늦게 닿아도 새 장은 남고, 새 장의 거두기는 그 장을 지운다."""
    _, key = _phone(conn, team.url, "wdn_a")
    _decision(conn, 7)
    assert apppush.send_note(_dec(7, title="첫 결정")) is True
    conn.execute("UPDATE issue_decision SET state='answered'")
    conn.commit()
    apppush.flush()
    _decision(conn, 7)
    assert apppush.send_note(_dec(7, title="둘째 결정")) is True
    first, clear, second = team.got
    phone = _Screen(key)
    assert phone.feed(first, second, clear) == {"wd.dec.7": "둘째 결정"}
    conn.execute("UPDATE issue_decision SET state='answered'")
    conn.commit()
    team.got.clear()
    apppush.flush()
    assert phone.feed(*team.got) == {}


def test_older_card_written_last_does_not_hide_the_newer(conn, team):
    """두 프로세스가 같은 표지로 보내고 이른 쪽이 나중에 적어도, 적힌 때는 폰에 선(늦은) 장의 것이다 — 아니면 거두기가 안 듣는다."""
    _stand(conn, "wd.dec.7", at="2026-12-21T20:00:00.500+09:00")
    apppush._stood(conn, "wd.dec.7", "2026-12-21T20:00:00.100+09:00", True)
    conn.commit()
    assert tuple(conn.execute("SELECT at, rang_at FROM app_tag").fetchone()) == (
        "2026-12-21T20:00:00.500+09:00", "2026-12-21T20:00:00.100+09:00")


def test_flush_forgets_old_sheets(conn, team):
    _, key = _phone(conn, team.url, "wdn_a")
    _stand(conn, "n1", "i2", at=_iso(days=retract.WINDOW_DAYS + 1))
    _stand(conn, "i3")
    apppush.flush()
    assert _tags(conn) == {"i3": 0}
    assert [d["close"] for _, d in _docs(team, key)] == [[]]      # 지운 행은 안 보낸다 — 나간 것은 처음 알리는 결정 수뿐이다


# ── 알림 쪽에 잇기 ───────────────────────────────────────────────────────────────────────────

def test_enabled_sinks(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(notify.config, "NOTIFY_SINKS", "webpush")
    assert notify.enabled_sinks() == ["webpush"]
    tracker.setting_set(conn, "app.push", "1")
    assert notify.enabled_sinks() == ["webpush", "app"]
    monkeypatch.setattr(notify.config, "NOTIFY_SINKS", "app,webpush")
    assert notify.enabled_sinks() == ["app", "webpush"]                              # 두 번 안 붙는다
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "discord")
    assert notify.enabled_sinks() == ["discord"]
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "")
    assert notify.enabled_sinks() == []
    monkeypatch.delenv("WATCHDOG_NOTIFY_SINKS")
    monkeypatch.setattr(notify.config, "NOTIFY_SINKS", "webpush")
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "없다.db"))
    assert notify.enabled_sinks() == ["webpush"]


def test_sink_state_reads_the_switch_through_its_own_conn(conn, monkeypatch):
    """화면 머리 띠·상태 표시줄(`sink_state`)은 이미 쥔 연결로 `app.push` 를 읽는다 — 부를 때마다 DB 를 또 열지 않는다."""
    monkeypatch.setattr(notify.config, "NOTIFY_SINKS", "none")
    tracker.setting_set(conn, "app.push", "1")
    monkeypatch.setattr(notify, "_ro_settings", lambda *k: pytest.fail("연결을 또 열었다"))
    assert notify.working_sinks(conn)[0] == ["app"]
    assert notify.sink_state(conn) is None
    assert notify.enabled_sinks(conn=conn) == ["none", "app"]
    tracker.setting_set(conn, "app.push", "")
    assert notify.enabled_sinks(conn=conn) == ["none"]


def test_core_sink_reaches_apppush(conn, team, monkeypatch):
    """`notify` 표의 `app` 이 이 모듈로 닿고, 원장 쓸기가 거두기까지 부른다."""
    _, key = _phone(conn, team.url, "wdn_a")
    monkeypatch.setattr(notify.config, "NOTIFY_SINKS", "none")
    monkeypatch.setattr(notify, "_CLEARERS", {"app": notify._app_clear})              # conftest 가 비운 표
    assert notify.sink("app")(_n(cls="todo", seq="n5", slot="n5")) is True
    assert [n for n, _ in retract._clearers()] == ["app"]
    tracker.setting_set(conn, retract.FROM_KEY, "0")
    nid = _note(conn, "decision", issue_id=7)
    conn.execute("INSERT INTO app_tag(tag,at) VALUES(?,?)", (f"n{nid}", _iso()))
    conn.commit()
    monkeypatch.setattr(retract, "resolved", lambda *a: True)
    team.got.clear()
    retract.sweep(conn, agents_state={}, kinds=("decision",))
    assert json.loads(apppush.unseal(key, team.got[0][1]["s"]))["close"] == [f"n{nid}"]
    assert conn.execute("SELECT cleared_at FROM notification WHERE id=?", (nid,)).fetchone()[0]


def test_preload_loads_apppush(conn, monkeypatch):
    """배포를 거치는 프로세스(머지 워커)가 첫 발송 때 새 판 파일을 읽지 않게 미리 싣는다."""
    import sys
    monkeypatch.delitem(sys.modules, "apppush")
    monkeypatch.setattr(notify, "enabled_sinks", lambda env=None: ["discord", "app"])
    notify.preload_sinks()
    assert "apppush" in sys.modules


def test_preload_loads_apppush_even_without_a_phone(conn, monkeypatch):
    """시작할 때 폰이 없어도 싣는다 — 오래 사는 머지 워커가 배포 뒤에 폰이 이어져 새 판 apppush 를 옛 notify 로 읽지 않게."""
    import sys
    monkeypatch.delitem(sys.modules, "apppush")
    monkeypatch.setattr(notify, "enabled_sinks", lambda env=None: [])
    notify.preload_sinks()
    assert "apppush" in sys.modules


def test_a_phone_linked_on_a_copied_db_does_not_wake_the_copied_phones_direct(conn, own, monkeypatch):
    """직접 길도 같다 — 복사된 폰의 주소로 Firebase 에 안 나간다. 새로 이은 폰만 받는다."""
    sent = _permits(monkeypatch)
    old, _ = _phone(conn, TEAM, "wdn_old", "addr-old")
    _lose_marker()
    new, _ = _phone(conn, TEAM, "wdn_new", "addr-new")
    assert apppush.send_note(_n()) is True
    assert [a for a, *_ in own.got] == ["addr-new"] and sent == []
    assert _err(conn, old) == "held" and _err(conn, new) == "" and _why(conn, old) == ("알림이 안 온다", app_view.WHY["held"])
    applink.set_push(conn, old, TEAM, "wdn_old", "addr-old")
    assert apppush.send_note(_n(seq="n6", slot="i6")) is True
    assert sorted(a for a, *_ in own.got[1:]) == ["addr-new", "addr-old"]


def test_a_held_phone_stays_held_even_when_the_marker_matches(conn, own):
    """`_routes` 는 행이 `held` 인 폰을 표지가 맞아도 붙든다 — 그 폰 자신의 `set_push` 만 푼다."""
    pid, _ = _phone(conn, addr="addr-a")
    conn.execute("UPDATE app_phone SET push_err='held' WHERE id=?", (pid,))
    conn.commit()
    assert applink.marker_ok(conn)
    assert apppush.send_note(_n()) is False
    assert own.got == [] and _err(conn, pid) == "held" and _tags(conn) == {}


def test_a_marker_lost_for_a_moment_heals_by_itself(conn, own):
    """표지를 한순간 못 읽은 때(파일 한도 따위) 알림이 한 번 막혀도, 표지가 다시 맞으면 다음 알림은 폰이 앱을 열지 않아도 간다."""
    pid, _ = _phone(conn, addr="addr-a")
    path, aside = applink.marker_path(), applink.marker_path() + ".aside"
    os.replace(path, aside)
    assert apppush.send_note(_n()) is False
    assert own.got == [] and _err(conn, pid) == "relink"
    os.replace(aside, path)
    assert apppush.send_note(_n(seq="n6", slot="i6")) is True
    assert [a for a, *_ in own.got] == ["addr-a"] and _err(conn, pid) == ""


# ── 바로 보내기 — 관제소 자기 키의 웹 푸시(이슈 #20775) ──────────────────────────────────────

class _Wp(_Own):
    """가짜 `wppush.Sender`. `frozen()` 은 그때의 키를 쥔 사본이고 기록(`got`, 어느 키로 보냈나 `keys`)은 함께 쓴다. 빈 키는 못 읽는 키다."""

    def __init__(self, key="K1"):
        super().__init__()
        self.key, self.keys = key, []

    def public(self):
        return self.key

    def frozen(self):
        one = _Wp(self.key)
        one.answers, one.got, one.keys = self.answers, self.got, self.keys
        return one

    def send(self, addr, data, **kw):
        self.keys.append(self.key)
        super().send(addr, data, **kw)

    @property
    def used(self):
        return [g[0] for g in self.got]


@pytest.fixture
def wp(conn, own, monkeypatch):
    """바로 보내기를 켠 운영 콘솔(물러서기는 끔). Firebase 키 파일도 있다(`own`)."""
    w = _Wp()
    monkeypatch.setattr(applink, "WP_SENDER", w)
    tracker.setting_set(conn, applink.DIRECT_KEY, "1")
    return w


def _keep_permit(conn, pid, server):
    """물러서기를 켰다 끈 관제소에 남은 허가증 — 길을 막는 것이 빈 칸이 아니라 규칙인지 보려고 손으로 심는다."""
    conn.execute("UPDATE app_phone SET server=?, permit='wdn_left' WHERE id=?", (server, pid))
    conn.commit()


def test_wp_beats_firebase_key(conn, team, own, wp, capfd):
    pid, key = _phone(conn, team.url, "wdn_a", "wp:a")
    assert apppush.send_note(_n(mode="sound")) is True
    (addr, data, high, timeout), = wp.got
    assert addr == "wp:a" and high is True and 0 < timeout <= apppush.SEND_SEC and own.got == [] and team.got == []
    assert set(data) == {"c", "s"} and json.loads(apppush.unseal(key, data["s"]))["title"] == "제목"
    assert _err(conn, pid) == "" and _tags(conn) == {"i5": 0} and "wp:a" not in capfd.readouterr().err


@pytest.mark.parametrize("ans,err", [(None, ""), ("push", "push"), ("unreached", "net"), ("gone", "gone"), ("size", "size"),
                                     (fcm.FcmError("push", maybe=True), "net"), ("키 없음", "no_key")])
def test_wp_never_posts_to_team(conn, team, own, wp, capfd, ans, err):
    """옮긴 폰의 알림은 되든 지든 팀 서버로 안 간다 — 허가증이 행에 남아 있어도 그렇다."""
    pid, _ = _phone(conn, team.url, "wdn_a", "wp:a")
    _keep_permit(conn, pid, team.url)
    if ans == "키 없음":
        wp.key = ""
    else:
        wp.answers["wp:a"] = ans
    assert apppush.send_note(_n()) is (err == "")
    assert _err(conn, pid) == err and _tags(conn) == ({"i5": 0} if err in ("", "net") and ans != "unreached" else {})
    assert conn.execute("SELECT addr FROM app_phone").fetchone()[0] == (applink.wppush.dead_mark("wp:a") if ans == "gone" else "wp:a")
    apppush.send_note(_n(seq="n6", slot="i6"))                                         # 죽은 표지만 남은 폰도 허가증으로 돌아가지 않는다
    _stand(conn, "n1", closing=1)
    apppush.flush()
    assert team.got == [] and own.got == []
    out = capfd.readouterr().err
    assert (f"폰 {pid}: " in out) == bool(err) and "wp:a" not in out and "wdn_left" not in out


@pytest.mark.parametrize("word", ["push", "unreached", "gone", "키 없음"])
def test_fallback_posts_to_team_when_wp_fails(conn, team, own, wp, word):
    tracker.setting_set(conn, applink.FALLBACK_KEY, "1")
    pid, _ = _phone(conn, team.url, "wdn_a", "wp:a")
    assert apppush.send_note(_n()) is True and team.got == [] and len(wp.got) == 1      # 되면 팀 서버는 안 부른다
    if word == "키 없음":
        wp.key = ""
    else:
        wp.answers["wp:a"] = word
    assert apppush.send_note(_n(seq="n6", slot="i6")) is True
    assert [b["permit"] for _, b in team.got] == ["wdn_a"] and own.got == [] and _err(conn, pid) == ""


def test_copy_db_gate_is_per_env(conn, own, wp, monkeypatch, tmp_path):
    """한 길의 키 자리를 줬다고 다른 길이 열리지 않는다."""
    _copy(monkeypatch, tmp_path)
    a, _ = _phone(conn, addr="wp:a")
    b, _ = _phone(conn, addr="addr-b")
    assert applink.marker_ok(conn)
    assert apppush.send_note(_n()) is False and wp.got == own.got == []
    monkeypatch.setenv("WATCHDOG_FIREBASE_KEY", str(tmp_path / "k.json"))
    assert apppush.send_note(_n()) is True
    assert wp.got == [] and [g[0] for g in own.got] == ["addr-b"]
    monkeypatch.delenv("WATCHDOG_FIREBASE_KEY")
    monkeypatch.setenv("WATCHDOG_APP_PUSH_KEY", str(tmp_path / "k.pem"))
    assert apppush.send_note(_n()) is True
    assert wp.used == ["wp:a"] and len(own.got) == 1
    assert _err(conn, a) == _err(conn, b) == ""                                        # 막힌 길은 말없이 건너뛴다


def test_restored_copy_root_does_not_wake_phones(conn, own, wp, monkeypatch, tmp_path):
    """사본에서 세운 자리(`console-copy --restore`)는 DB·표지·키가 모두 제자리라 운영으로 보인다 — 표지 `copy-of` 가 두 직접 길을 막는다."""
    _phone(conn, addr="wp:a")
    _phone(conn, addr="b")
    mark = tmp_path / "copy-of"
    monkeypatch.setattr(apppush.teamapi, "COPY_OF", str(mark))      # 절대 경로라 상태 뿌리와 잇지 않는다 — 운영 자리의 표지를 만지지 않게
    mark.write_text("x", encoding="utf-8")
    assert apppush.send_note(_n()) is False and wp.got == [] and own.got == []
    mark.unlink()
    assert apppush.send_note(_n()) is True and len(wp.got) == len(own.got) == 1


def test_missing_marker_holds_wp(conn, team, own, wp):
    pid, _ = _phone(conn, addr="wp:a")
    _keep_permit(conn, pid, team.url)                                                  # 루프백 서버의 면제도 옮긴 폰에는 길이 아니다
    _lose_marker()
    assert apppush.send_note(_n()) is False
    assert wp.got == [] and team.got == [] and _err(conn, pid) == "relink" and _tags(conn) == {}
    applink.set_push(conn, pid, addr="wp:a")
    assert apppush.send_note(_n()) is True and wp.used == ["wp:a"]


def test_two_ways_together(conn, team, own, wp):
    a, ka = _phone(conn, team.url, "wdn_a", "wp:a")
    b, kb = _phone(conn, team.url, "wdn_b")
    assert apppush.send_note(_n()) is True
    assert wp.used == ["wp:a"] and [x["permit"] for _, x in team.got] == ["wdn_b"]
    assert json.loads(apppush.unseal(ka, wp.got[0][1]["s"])) == json.loads(apppush.unseal(kb, team.got[0][1]["s"]))
    assert _err(conn, a) == _err(conn, b) == ""


def test_sent_mark_any_way(conn, team, own, wp):
    a, _ = _phone(conn, addr="wp:a")
    b, _ = _phone(conn, team.url, "wdn_b")
    c, _ = _phone(conn, addr="addr-c")
    d, _ = _phone(conn, addr="wp:d")
    wp.answers["wp:d"] = "push"
    before = datetime.datetime.now().isoformat(timespec="seconds")
    assert apppush.send_note(_n()) is True
    sent = {p["id"]: p["sent_at"] for p in applink.phones(conn)}
    assert all(sent[i] >= before for i in (a, b, c)) and sent[d] == ""
    assert {r[0] for r in conn.execute("SELECT k FROM app_mark")} == {"sent"}


def test_sent_mark_and_result_commit_together(conn, wp, monkeypatch):
    """결과를 못 적으면 보낸 때도 안 남는다."""
    pid, _ = _phone(conn, addr="wp:a")

    def boom(_conn):
        raise tracker.sqlite3.OperationalError("database is locked")
    apppush.record([(pid, "", "wp:a", "", False)], boom)
    assert conn.execute("SELECT COUNT(*) FROM app_mark").fetchone()[0] == 0
    apppush.record([(pid, "", "wp:a", "", False)])
    assert conn.execute("SELECT push_at FROM app_phone").fetchone()[0] and applink.phones(conn)[0]["sent_at"]


def test_plan_survives_key_change(conn, team, own, wp):
    """길을 고른 뒤에 키를 갈고 주소를 비워도 그 길로 가고, 늦은 결과는 새 길의 폰 행을 안 바꾼다."""
    a, ka = _phone(conn, addr="wp:a")
    b, _ = _phone(conn, addr="wp:b")
    plan = apppush.plan(conn)
    wp.key = "K2"
    conn.execute("UPDATE app_phone SET addr=''")
    conn.commit()
    wp.answers["wp:b"] = "gone"
    got = apppush.send(plan, {"v": 1, "op": "x"}, True)
    assert sorted(wp.used) == ["wp:a", "wp:b"] and wp.keys == ["K1", "K1"]
    assert sorted(r[3] for r in got) == ["", "gone"]
    apppush.record(got)
    assert [tuple(r) for r in conn.execute("SELECT addr, push_err FROM app_phone")] == [("", ""), ("", "")]
    wp.answers.clear()
    assert [r[3:] for r in apppush.send(plan, {"v": 1, "op": "x"}, True)] == [("", False)] * 2      # 같은 계획을 두 번 써도 앞 결과가 안 섞인다
    assert "wp:a" not in repr(plan) and ka not in repr(plan)


def test_plan_for_one_phone(conn, team, own, wp):
    a, _ = _phone(conn, addr="wp:a")
    b, _ = _phone(conn, team.url, "wdn_b")
    assert [r[0] for r in apppush.send(apppush.plan(conn, only=a), {"v": 1}, True)] == [a] and team.got == []
    assert [r[0] for r in apppush.send(apppush.plan(conn, only=b), {"v": 1}, True)] == [b] and len(wp.got) == 1
    assert apppush.send(apppush.plan(conn, only=999), {"v": 1}, True) == []


def test_clear_goes_by_wp(conn, team, own, wp):
    _, key = _phone(conn, team.url, "wdn_a", "wp:a")
    _stand(conn, "n1", closing=1)
    apppush.flush()
    (addr, data, high, _), = wp.got
    assert addr == "wp:a" and high is False and json.loads(apppush.unseal(key, data["s"]))["op"] == "clear"
    assert _tags(conn) == {} and team.got == []


def test_consoles_with_direct_off_never_touch_the_wp_key(conn, team, own, monkeypatch):
    class No:
        def __getattr__(self, name):
            pytest.fail(f"끈 관제소가 웹 푸시 키를 만졌다: {name}")
    monkeypatch.setattr(applink, "WP_SENDER", No())
    _phone(conn, team.url, "wdn_a", "addr-a")
    _phone(conn, team.url, "wdn_b", "wp:b")
    assert apppush.send_note(_n()) is True
    assert [g[0] for g in own.got] == ["addr-a"] and [b["permit"] for _, b in team.got] == ["wdn_b"]
    assert [p["way"] for p in applink.phones(conn)] == ["own", "server"]


def test_wp_through_the_real_sender(conn, team, own, monkeypatch, tmp_path):
    """대역이 아니라 진짜 보내개로 — 만든 키로 서명한 요청이 폰 주소로 나가고 팀 서버는 조용하다."""
    path, seen = str(tmp_path / "k.pem"), []
    public = applink.wppush.make_key(path)

    class Ok:
        def read(self):
            return b""

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(applink, "WP_SENDER", applink.wppush.Sender(path, urlopen=lambda req, timeout=None: seen.append(req) or Ok()))
    tracker.setting_set(conn, applink.DIRECT_KEY, "1")
    assert applink.vapid(conn) == public
    pid, key = _phone(conn, addr="wp:a:b")
    assert apppush.send_note(_n()) is True and team.got == []
    assert seen[0].full_url.endswith("/a:b") and seen[0].headers["Authorization"].endswith("k=" + public)
    assert json.loads(apppush.unseal(key, json.loads(seen[0].data)["s"]))["title"] == "제목"
    os.remove(path)
    assert apppush.send_note(_n()) is False and _err(conn, pid) == "no_key" and len(seen) == 1


# ── 열린 결정의 수(이슈 #20766) ──────────────────────────────────────────────────────────────

SENT_KEY = "app.dec_sent"


def _docs(team, key):
    return [(b["high"], json.loads(apppush.unseal(key, b["s"]))) for _, b in team.got]


def _answer_one(conn, iid):
    conn.execute("UPDATE issue_decision SET state='answered' WHERE id=(SELECT MIN(id) FROM issue_decision WHERE issue_id=? AND state='open')", (iid,))
    conn.commit()


def test_note_carries_the_open_decision_count(conn, team):
    _, key = _phone(conn, team.url, "wdn_a")
    iid = _issue(conn)
    _decision(conn, iid)
    _decision(conn, iid)
    before = time.time_ns() // 1_000_000
    assert apppush.send_note(_dec(iid)) is True
    (_, doc), = _docs(team, key)
    assert doc["dec"] == 2 and before <= doc["dec_at"] <= time.time_ns() // 1_000_000
    assert tracker.setting_get(conn, SENT_KEY) == "2"


def test_deferred_decision_is_not_counted(conn, team):
    _, key = _phone(conn, team.url, "wdn_a")
    iid = _issue(conn)
    _decision(conn, iid)
    _decision(conn, iid, deferred="2026-12-14T11:00:00")
    apppush.send_note(_n())
    assert _docs(team, key)[0][1]["dec"] == 1


def test_count_is_taken_before_it_is_stamped(conn, monkeypatch):
    seen = []

    def count(c):
        seen.append(time.time_ns() // 1_000_000)
        time.sleep(0.02)
        return types.SimpleNamespace(n=3)

    monkeypatch.setattr(menucount, "decision_count", count)
    got = apppush.dec_count(conn)
    assert got["dec"] == 3 and got["dec_at"] <= seen[0]


def test_one_of_two_answered_sends_a_count_only_clear_once(conn, team):
    _, key = _phone(conn, team.url, "wdn_a")
    iid = _issue(conn)
    _decision(conn, iid)
    _decision(conn, iid)
    apppush.send_note(_dec(iid))
    team.got.clear()
    _answer_one(conn, iid)
    apppush.flush()
    (high, doc), = _docs(team, key)
    assert high is False and set(doc) == {"v", "op", "close", "dec", "dec_at"}
    assert (doc["op"], doc["close"], doc["dec"]) == ("clear", [], 1)
    assert tracker.setting_get(conn, SENT_KEY) == "1" and _tags(conn) == {f"wd.dec.{iid}": 0}
    team.got.clear()
    apppush.flush()
    assert team.got == []


def test_count_clear_is_sent_again_until_a_phone_takes_it(conn, team, monkeypatch):
    """아무도 못 받은 수는 다시 보내되, 같은 수를 쓸기마다 되풀이하지 않는다. 수가 바뀌면 바로 보낸다."""
    _, key = _phone(conn, team.url, "wdn_a")
    iid = _issue(conn)
    _decision(conn, iid)
    team.answers["wdn_a"] = (401, {"error": "permit"})
    for _ in range(3):
        apppush.flush()
    assert len(team.got) == 1 and tracker.setting_get(conn, SENT_KEY) == ""
    apppush.send_note(_n())                                  # 아무도 못 받은 알림도 적지 않는다
    assert tracker.setting_get(conn, SENT_KEY) == ""
    team.got.clear()
    _decision(conn, iid)
    apppush.flush()
    apppush.flush()
    assert len(team.got) == 1
    team.answers.clear()
    team.got.clear()
    apppush.flush()
    assert team.got == []                                    # 아직 한 시간이 안 됐다
    later = pushrules.now_dt() + datetime.timedelta(minutes=apppush.DEC_RETRY_MIN + 1)
    monkeypatch.setattr(pushrules, "now_dt", lambda: later)
    apppush.flush()
    assert _docs(team, key)[0][1]["dec"] == 2 and tracker.setting_get(conn, SENT_KEY) == "2"


def test_retract_sweep_reaches_the_count_clear(conn, team, monkeypatch):
    """결정 둘 가운데 하나를 답한 직후의 쓸기 — 거둘 결정 장이 없어도 수는 나간다."""
    _, key = _phone(conn, team.url, "wdn_a")
    monkeypatch.setattr(notify, "enabled_sinks", lambda env=None: ["app"])
    monkeypatch.setattr(notify, "_CLEARERS", {"app": notify._app_clear})      # conftest 가 비워 둔다
    iid = _issue(conn)
    _decision(conn, iid)
    _decision(conn, iid)
    apppush.send_note(_dec(iid))
    team.got.clear()
    _answer_one(conn, iid)
    retract.sweep(conn, agents_state={}, kinds=("decision",))
    assert [(d["op"], d["close"], d["dec"]) for _, d in _docs(team, key)] == [("clear", [], 1)]


def test_failed_count_leaves_the_note_and_the_clear_as_before(conn, team, monkeypatch, capfd):
    _, key = _phone(conn, team.url, "wdn_a")

    def boom(c):
        raise KeyError("비밀 글")

    monkeypatch.setattr(menucount, "decision_count", boom)
    assert apppush.send_note(_n()) is True
    (_, doc), = _docs(team, key)
    assert "dec" not in doc and "dec_at" not in doc
    err = capfd.readouterr().err
    assert "KeyError" in err and "비밀 글" not in err
    team.got.clear()
    apppush.flush()
    assert team.got == []                                    # 못 셌고 거둘 것도 없다
    _stand(conn, "n1", closing=1)
    apppush.flush()
    assert set(_docs(team, key)[0][1]) == {"v", "op", "close"}
    assert tracker.setting_get(conn, SENT_KEY) == ""


def test_no_phone_means_no_counting(conn, monkeypatch):
    called = []
    monkeypatch.setattr(menucount, "decision_count", lambda c: called.append(1) or types.SimpleNamespace(n=1))
    apppush.send_note(_n())
    apppush.flush()
    assert called == []


def test_count_fields_stay_within_the_byte_limit(conn, team):
    _, key = _phone(conn, team.url, "wdn_a")
    apppush.send_note(_n(body="가" * 3000))
    raw = apppush.unseal(key, team.got[0][1]["s"])
    assert len(raw) <= 2800 and json.loads(raw)["dec"] == 0 and json.loads(raw)["body"].endswith("…")


# ── 한눈 알림(이슈 #20886) ───────────────────────────────────────────────────────────────────

GLANCE = {"v": 1, "op": "glance", "at": 1, "run": 9, "pcs": []}


def test_glance_ttl_without_fold(conn, team, monkeypatch):
    """고른 폰에만, 보통 급하기로, 2,100초만 맡기고 표지는 없다. 선 장으로도 안 적는다."""
    a, key = _phone(conn, team.url, "wdn_a")
    b, _ = _phone(conn, team.url, "wdn_b")
    _phone(conn, team.url, "wdn_c")
    team.answers["wdn_b"] = (502, {"error": "push"})
    assert apppush.glance(GLANCE, {a, b}) == {a}
    bodies = {body["permit"]: body for _, body in team.got}
    assert set(bodies) == {"wdn_a", "wdn_b"}
    assert set(bodies["wdn_a"]) == {"permit", "c", "s", "high", "ttl"} and bodies["wdn_a"]["ttl"] == 2100 and bodies["wdn_a"]["high"] is False
    assert json.loads(apppush.unseal(key, bodies["wdn_a"]["s"])) == GLANCE
    assert _errs(conn) == {"wdn_a": "", "wdn_b": "push", "wdn_c": ""} and _tags(conn) == {}


def test_glance_dead_phone_drops_out(conn, team):
    a, _ = _phone(conn, team.url, "wdn_a")
    team.answers["wdn_a"] = (410, {"error": "gone"})
    assert apppush.glance(GLANCE, {a}) == set() and applink.push_targets(conn) == []


def test_glance_copy_db_does_not_send(conn, monkeypatch):
    """사본 DB 는 운영 팀 서버로 안 나간다."""
    monkeypatch.setattr(apppush, "_post", lambda *a: pytest.fail("사본이 보냈다"))
    a, _ = _phone(conn, TEAM, "wdn_a")
    assert apppush.glance(GLANCE, {a}) == set() and _errs(conn) == {"wdn_a": ""}


def test_kept_fold_gets_the_console_name(conn, team):
    _phone(conn, team.url, "wdn_a")
    apppush.send(apppush.plan(conn), {"v": 1}, True, {"ttl": 60, "fold": apppush.WATCH_FOLD})
    (_, body), = team.got
    assert (body["ttl"], body["fold"]) == (60, apppush.WATCH_FOLD + applink.console_id(conn))
