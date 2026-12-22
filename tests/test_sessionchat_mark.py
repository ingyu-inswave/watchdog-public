"""마킹 「이 이슈 세션에 보내기」(이슈 #1181 조각 4) — 서버가 그 자리를 찍어 PNG 를 붙인 대화 글로 보낸다.

지키는 것: 마크 꼴은 `inbox.parse_mark` 그대로 거른다, 산 세션이 없으면 아무것도 안 찍는다, 찍는 주소는 관제소
origin 뿐이다(SSRF), 선택자가 안 잡히면 뷰포트·캡처가 죽으면 글만 보내고 그 사실을 글에 적는다, 라우트는 폼
토큰·JSON 이다, `web/mark.js` 는 산 세션이 붙은 이슈 화면에서만 갈래를 낸다. 캡처 서브프로세스는 가짜로 바꾸고,
진짜 Playwright 가 있으면 콘솔이 제 화면을 찍는 한 판(교착 없음)을 진짜로 돈다.
"""
import json
import os
import shutil
import subprocess
import sys

import pytest

import config
import console
import imgcap
import inbox
import relayproto
import sessionchat
import sessionchat_data as sd
import tracker
import ui
from helpers import LiveConsole, make_test_pki
from test_inbox import _mark
from test_sessionchat_js import _node
from test_sessionchat_routes import _issue, _post_form, _wait, env, sock  # noqa: F401 — 픽스처

BASE = "https://127.0.0.1:8278"
PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser(
    "~/git/EdgeSquare/tests/e2e/node_modules/playwright")


@pytest.fixture(autouse=True)
def _kst():
    with sd.pinned_tz("Asia/Seoul"):
        yield


# ── 공개키 핀 · origin ───────────────────────────────────────────────────

def test_spki_pin_matches_openssl(tmp_path):
    """`--trust-spki` 값 — openssl 로 뽑은 SPKI sha256 base64 와 같아야 Chromium 이 그 인증서를 받는다."""
    if not shutil.which("openssl"):
        pytest.skip("openssl 없음")
    pki = make_test_pki(tmp_path)
    want = subprocess.run(
        f"openssl x509 -in {pki['cert']} -pubkey -noout | openssl pkey -pubin -outform der"
        " | openssl dgst -sha256 -binary | base64", shell=True, capture_output=True, text=True,
        check=True).stdout.strip()
    assert sessionchat.spki_pin(pki["cert"]) == want
    assert sessionchat.spki_pin(pki["ca"]) not in ("", want)        # 다른 키는 다른 핀
    (tmp_path / "junk.crt").write_text("-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n")
    assert sessionchat.spki_pin(str(tmp_path / "junk.crt")) == ""
    assert sessionchat.spki_pin(str(tmp_path / "none.crt")) == ""


@pytest.mark.parametrize("base, path, want", [
    (BASE, "/issues/7", BASE + "/issues/7"),
    (BASE + "/", "/issues?view=flow", BASE + "/issues?view=flow"),
    (BASE, "//evil.example/x", None),
    (BASE, "/\\evil.example/x", None),
    (BASE, "https://evil.example/", None),
    (BASE, "evil", None),
    (BASE, "/issues/7\n", None),
    (BASE, "/a b", None),
    ("", "/issues/7", None),
    ("ftp://127.0.0.1", "/issues/7", None),
])
def test_own_url_only_on_the_console_origin(base, path, want):
    assert sessionchat.own_url(base, path) == want


# ── 캡처 서브프로세스(가짜) ────────────────────────────────────────────────

def _fake_run(rc=0, write=True, err="", exc=None):
    calls = []

    def run(args, **kw):
        calls.append((args, kw))
        if exc:
            raise exc
        if write:
            out = args[args.index("--out") + 1]
            with open(out, "wb") as f:
                f.write(sd.PNG)
        return subprocess.CompletedProcess(args, rc, "", err)
    return calls, run


def _m(**kw):
    m, why = inbox.parse_mark(_mark(**kw))
    assert why is None
    return m


def test_capture_args_carry_viewport_selector_fallback_and_pin(tmp_path):
    calls, run = _fake_run()
    out = str(tmp_path / "s.png")
    assert sessionchat.capture_mark(_m(vw=1600, vh=900), BASE + "/issues", out, pin="PIN=", run=run) == ("spot", "")
    (args, kw), = calls
    assert args[:3] == [sys.executable, sessionchat.CAPTURE, "shot"]
    assert os.path.isfile(sessionchat.CAPTURE)
    pairs = dict(zip(args[3::1], args[4::1]))
    assert pairs["--url"] == BASE + "/issues" and pairs["--width"] == "1600" and pairs["--height"] == "900"
    assert pairs["--selector"] == "main > div.card:nth-child(2)" and pairs["--trust-spki"] == "PIN="
    assert pairs["--selector-timeout"] == str(sessionchat.CAPTURE_SELECTOR_MS)
    assert "--fallback-viewport" in args and kw["timeout"] == sessionchat.CAPTURE_TIMEOUT_S
    # 화면 전체 마크는 선택자를 안 싣고 뷰포트다. 핀이 없으면 안 싣는다. 터무니없는 폭은 조인다.
    calls, run = _fake_run()
    assert sessionchat.capture_mark(_m(selector="", vw=99999), BASE + "/", out, run=run) == ("screen", "")
    args = calls[0][0]
    assert "--selector" not in args and "--trust-spki" not in args and "--fallback-viewport" not in args
    assert args[args.index("--width") + 1] == "3840"


@pytest.mark.parametrize("fake, want", [
    (dict(rc=3), ("fallback", "")),
    (dict(rc=1, write=False, err="x\ncapture shot: net::ERR_CERT_AUTHORITY_INVALID\n"),
     ("fail", "capture shot: net::ERR_CERT_AUTHORITY_INVALID")),
    (dict(rc=0, write=False), ("fail", "종료 코드 0")),
    (dict(exc=subprocess.TimeoutExpired("capture", 20)), ("fail", "20초 안에 못 찍었다")),
    (dict(exc=FileNotFoundError("node")), ("fail", "node")),
])
def test_capture_outcomes(tmp_path, fake, want):
    _calls, run = _fake_run(**fake)
    assert sessionchat.capture_mark(_m(), BASE + "/issues", str(tmp_path / "s.png"), run=run) == want


# ── 글 ───────────────────────────────────────────────────────────────────

def test_mark_text_memo_first_then_mark_body_with_full_address_and_capture_line():
    m = _m(memo="여기 글자가 잘린다\n둘째 줄")
    t = sessionchat.mark_text(m, BASE + m["path"], "spot")
    head, rest = t.split("\n\n", 1)
    assert head == "[화면 마킹] 여기 글자가 잘린다\n둘째 줄"                   # 메모는 줄째로 맨 앞
    assert rest.startswith("화면: " + BASE + "/issues?state=open (이슈) · 1280×800\n")
    assert "자리: main > div.card:nth-child(2)\n글: 「열린 이슈 12건」\n좌표: 10,20 · 300×40\n" in t
    assert t.endswith("캡처: 그 자리를 찍어 붙였다")
    assert sessionchat.mark_text(m, BASE, "fallback").endswith(sessionchat.SHOT_NOTE["fallback"])
    assert sessionchat.mark_text(m, BASE, "fail", "시간 초과").endswith("화면을 찍지 못했다 — 글만 보낸다(시간 초과)")
    assert "자리: (화면 전체)" in sessionchat.mark_text(_m(selector=""), BASE, "screen")


# ── send_mark(소켓·기록은 가짜) ────────────────────────────────────────────

def _send_mark(conn, iid, payload, *, agents, capture, base=BASE):
    posted = []

    def post(sock_path, text, **kw):
        posted.append((sock_path, text))
    code, obj = sessionchat.send_mark(
        conn, iid, payload, base=base, pin="P", agents=agents, agents_err="ssh 시간 초과",
        capture=capture, now=sd.NOW, agents_all=lambda: ([], ""), resume=lambda *a: (True, ""),
        lookup=lambda s: {"pid": 4242, "sock": "/tmp/s.sock"}, post=post, sock_exists=lambda p: True)
    return code, obj, posted


def _cap(shot="spot", write=True):
    seen = []

    def capture(m, url, out, *, pin=""):
        seen.append((url, m["selector"], pin))
        if write:
            with open(out, "wb") as f:
                f.write(sd.PNG)
        return shot, ("죽었다" if shot == "fail" else "")
    return seen, capture


def test_send_mark_live_session_gets_memo_and_png(conn):
    iid = sd.issue_with_session(conn)
    seen, capture = _cap()
    code, obj, posted = _send_mark(conn, iid, _mark(memo="단추가 겹친다"), agents=sd.live(), capture=capture)
    assert code == 200 and obj["ok"] and obj["mode"] == "socket" and obj["shot"] == "spot"
    assert obj["note"] == "세션에 보냈다 — 그 자리를 찍어 붙였다"
    assert seen == [(BASE + "/issues?state=open", "main > div.card:nth-child(2)", "P")]
    (sock_path, body), = posted
    assert sock_path == "/tmp/s.sock" and "[화면 마킹] 단추가 겹친다" in body
    assert "화면: " + BASE + "/issues?state=open" in body and "캡처: 그 자리를 찍어 붙였다" in body
    files = tracker.files_for(conn, iid)
    assert len(files) == 1 and files[0]["name"].startswith("mark-") and files[0]["name"].endswith(".png")
    import issue_file
    assert issue_file.path_for(iid, files[0]["id"]) in body
    chat = conn.execute("SELECT mode, fids, text FROM issue_session_chat").fetchone()
    assert chat[0] == "socket" and chat[1] == str(files[0]["id"]) and chat[2].startswith("[화면 마킹]")


def test_send_mark_capture_failure_still_sends_the_text(conn):
    iid = sd.issue_with_session(conn)
    _seen, capture = _cap("fail", write=False)
    code, obj, posted = _send_mark(conn, iid, _mark(), agents=sd.live(), capture=capture)
    assert code == 200 and obj["shot"] == "fail" and len(posted) == 1
    assert "캡처: 화면을 찍지 못했다 — 글만 보낸다(죽었다)" in posted[0][1]
    assert tracker.files_for(conn, iid) == [] and "첨부 이미지" not in posted[0][1]


def test_send_mark_never_retakes_the_picture_the_person_took_out(conn):
    """팀원 콘솔의 「그림 빼기」(이슈 #20568 판 4) — 서버가 그 자리를 도로 찍어 붙이면 뺀 화면이 팀 첨부로 간다. 못 찍은 자리는 지금처럼 찍는다."""
    iid = sd.issue_with_session(conn)
    seen, capture = _cap()
    place = {"n": 1, "kind": "el", "selector": "#a", "excerpt": "", "rect": None, "note": "", "pic": "", "nopic": "user"}
    code, obj, posted = _send_mark(conn, iid, _mark(places=[place]), agents=sd.live(), capture=capture)
    assert code == 200 and obj["shot"] == "none" and seen == [] and tracker.files_for(conn, iid) == []
    assert "그림 없음(사람이 뺐다)" in posted[0][1] and "찍어 붙였다" not in posted[0][1]
    code, obj, _ = _send_mark(conn, iid, _mark(places=[{**place, "nopic": "fail"}]), agents=sd.live(), capture=capture)
    assert code == 200 and obj["shot"] == "spot" and len(seen) == 1


def test_send_mark_fallback_sends_viewport_and_says_so(conn):
    iid = sd.issue_with_session(conn)
    _seen, capture = _cap("fallback")
    code, obj, posted = _send_mark(conn, iid, _mark(), agents=sd.live(), capture=capture)
    assert code == 200 and obj["shot"] == "fallback" and "첨부 이미지 1장" in posted[0][1]
    assert sessionchat.SHOT_NOTE["fallback"] in posted[0][1] and len(tracker.files_for(conn, iid)) == 1


@pytest.mark.parametrize("payload, agents, base, code, why", [
    (_mark(memo=" "), sd.live(), BASE, 400, "메모가 비었다"),
    (_mark(path="//evil.example/x"), sd.live(), BASE, 400, "관제소 경로가 아니다"),
    (_mark(), None, BASE, 502, "세션 목록을 못 물어봤다: ssh 시간 초과"),
    (_mark(), {}, BASE, 409, sessionchat.MARK_NO_LIVE),
    (_mark(), sd.live(pid=""), BASE, 409, sessionchat.MARK_NO_LIVE),
    (_mark(), sd.live(), "", 400, sessionchat.MARK_NOT_OURS),
])
def test_send_mark_refusals_capture_and_send_nothing(conn, payload, agents, base, code, why):
    iid = sd.issue_with_session(conn)
    seen, capture = _cap()
    got, obj, posted = _send_mark(conn, iid, payload, agents=agents, capture=capture, base=base)
    assert got == code and why in obj["error"]
    assert seen == [] and posted == [] and tracker.files_for(conn, iid) == []


def test_send_mark_rechecks_the_session_after_capture_and_never_resumes(conn):
    """찍는 데 시간이 걸린다(이슈 #1181 리뷰) — 찍은 뒤 다시 물어 세션이 멈췄으면 409 로 끝내고 아무것도 안 보낸다.
    다시 묻기를 못 하면 502. 그 사이를 빠져나가 send 가 resume 갈래로 가도 이어 띄우지 않는다(_no_resume)."""
    iid = sd.issue_with_session(conn)
    seen, capture = _cap()
    posted = []
    base = dict(base=BASE, pin="", agents=sd.live(), agents_err="", capture=capture, now=sd.NOW,
                agents_all=lambda: ([{"id": sd.BG, "sid": sd.SID, "pid": "", "cwd": "/tmp"}], ""),
                resume=lambda *a: (_ for _ in ()).throw(AssertionError("resume 을 부르면 안 된다")),
                post=lambda sock_path, text, **kw: posted.append(text), sock_exists=lambda p: True)
    code, obj = sessionchat.send_mark(conn, iid, _mark(), agents_again=lambda: (sd.live(pid=""), ""),
                                      lookup=lambda s: {"pid": 4242, "sock": "/tmp/s.sock"}, **base)
    assert (code, obj["error"]) == (409, sessionchat.MARK_STOPPED) and len(seen) == 1
    code, obj = sessionchat.send_mark(conn, iid, _mark(), agents_again=lambda: (None, "ssh 끊김"),
                                      lookup=lambda s: {"pid": 4242, "sock": "/tmp/s.sock"}, **base)
    assert code == 502 and "ssh 끊김" in obj["error"]
    # 다시 묻기는 살았다고 했는데 레지스트리에는 없다(그 사이 멈춤) → send 의 resume 갈래 → 거절, 첨부도 거둔다
    code, obj = sessionchat.send_mark(conn, iid, _mark(), agents_again=lambda: (sd.live(), ""),
                                      lookup=lambda s: None, **base)
    assert code == 502 and sessionchat.MARK_STOPPED in obj["error"]
    assert posted == [] and tracker.files_for(conn, iid) == []
    code, obj = sessionchat.send_mark(conn, iid, _mark(), agents_again=lambda: (sd.live(), ""),
                                      lookup=lambda s: {"pid": 4242, "sock": "/tmp/s.sock"}, **base)
    assert code == 200 and obj["shot"] == "spot" and len(posted) == 1


# ── 자리 여럿(이슈 #20485 판 2) — 오린 그림이 오면 서버는 찍지 않는다 ─────────────────

_JPEG = b"\xff\xd8\xff\xe0" + b"j" * 32


def _places(*kinds, pic=True):
    return [{"n": i, "kind": k, "selector": "" if k == "whole" else f"div.P{i}", "excerpt": "",
             "rect": {"x": i, "y": i, "w": 10, "h": 10}, "pic": f"pic{i}" if pic else ""}
            for i, k in enumerate(kinds, 1)]


def _no_capture(*a, **kw):
    raise AssertionError("그림이 왔으면 찍지 않는다")


def _send_mark_pics(conn, iid, payload, pics, *, capture=_no_capture):
    posted = []
    code, obj = sessionchat.send_mark(
        conn, iid, payload, base=BASE, pin="P", agents=sd.live(), agents_err="",
        capture=capture, now=sd.NOW, agents_all=lambda: ([], ""), resume=lambda *a: (True, ""),
        lookup=lambda s: {"pid": 4242, "sock": "/tmp/s.sock"},
        post=lambda sock_path, text, **kw: posted.append(text), sock_exists=lambda p: True, pics=pics)
    return code, obj, posted


def test_send_mark_with_pictures_does_not_capture(conn):
    iid = sd.issue_with_session(conn)
    code, obj, posted = _send_mark_pics(conn, iid, _mark(places=_places("el", "area")),
                                        {"pic1": _JPEG, "pic2": _JPEG})
    assert code == 200 and obj["shot"] == "pics" and obj["note"] == "세션에 보냈다 — 찍은 사람이 그림 2장을 붙였다"
    (body,) = posted
    assert "자리 1: div.P1" in body and "자리 2: (끌어 고름) div.P2" in body
    assert "캡처: 찍은 사람이 그림 2장을 붙였다" in body
    names = sorted(f["name"] for f in tracker.files_for(conn, iid))
    assert len(names) == 2 and names[0].startswith("mark-") and names[0].endswith("-1.jpg") and names[1].endswith("-2.jpg")
    assert f"  그림: {names[0]}" in body.split("\n")
    chat = conn.execute("SELECT fids FROM issue_session_chat").fetchone()
    assert len(chat[0].split(",")) == 2


def test_send_mark_two_places_without_pictures_sends_text_only(conn):
    iid = sd.issue_with_session(conn)
    code, obj, posted = _send_mark_pics(conn, iid, _mark(places=_places("el", "whole", pic=False)), None)
    assert code == 200 and obj["shot"] == "none"
    assert "캡처: 그림 없이 보냈다" in posted[0] and tracker.files_for(conn, iid) == []


def test_send_mark_single_place_without_picture_still_captures(conn):
    iid = sd.issue_with_session(conn)
    seen, capture = _cap()
    code, obj, posted = _send_mark_pics(conn, iid, _mark(places=_places("el", pic=False)), {}, capture=capture)
    assert code == 200 and obj["shot"] == "spot" and seen and seen[0][1] == "main > div.card:nth-child(2)"
    assert "캡처: 그 자리를 찍어 붙였다" in posted[0]


def _two_screens(places, **kw):
    return _mark(path="/issues", title="이슈", vw=1040, vh=760, places=places, **kw,
                 screens=[{"path": "/issues", "title": "이슈", "vw": 1040, "vh": 760},
                          {"path": "/merge", "title": "머지 큐", "vw": 800, "vh": 600}])


def test_send_mark_two_screens_writes_full_urls(conn):
    """화면이 둘인 마크 — 세션에 가는 글에 화면 1·2 머리가 관제소 주소까지 붙은 전체 주소로 선다(이슈 #20568)."""
    iid = sd.issue_with_session(conn)
    code, obj, posted = _send_mark_pics(conn, iid, _two_screens([{**_places("el")[0]}, {**_places("el", "el")[1], "s": 1}]),
                                        {"pic1": _JPEG, "pic2": _JPEG})
    assert code == 200 and obj["shot"] == "pics"
    lines = posted[0].split("\n")
    assert f"화면 1: {BASE}/issues (이슈) · 1040×760" in lines and f"화면 2: {BASE}/merge (머지 큐) · 800×600" in lines
    assert lines.index(f"화면 1: {BASE}/issues (이슈) · 1040×760") < lines.index("자리 1: div.P1") < lines.index(f"화면 2: {BASE}/merge (머지 큐) · 800×600") < lines.index("자리 2: div.P2")


def test_send_mark_refuses_a_foreign_second_screen(conn):
    iid = sd.issue_with_session(conn)
    payload = _mark(screens=[{"path": "/a", "vw": 1, "vh": 1}, {"path": "//evil.test/x", "vw": 1, "vh": 1}], places=_places("el", pic=False))
    code, obj, posted = _send_mark_pics(conn, iid, payload, None)
    assert code == 400 and "관제소 경로" in obj["error"] and posted == []


def _full_mark(memo=inbox.MARK_MEMO_MAX, n=inbox.MARK_MAX_PLACES):
    """상한까지 채운 마크 — 화면과 자리가 열둘, 칸마다 제 상한까지, 주소는 서버가 세 글자로 바꾸는 글자로."""
    sc = [{"path": "/" + "$" * 399, "title": f"{i:02d}" + "제" * 118, "vw": 100000, "vh": 100000} for i in range(12)]
    return _mark(**sc[0], memo="가" * memo, screens=sc, places=[
        {"n": 10 + i, "s": i % 12, "kind": "area", "selector": "s" * 400, "excerpt": "글" * 80, "note": "메" * 200,
         "rect": {"x": -100000, "y": -100000, "w": -100000, "h": -100000}, "pic": f"pic{10 + i}",
         "shell": {"vw": 100000, "vh": 100000}} for i in range(n)])


def test_send_mark_takes_the_largest_legal_mark(conn):
    """보통 글 상한 8,000자는 마크에 안 걸린다(이슈 #20568) — 담기가 받는 마크는 세션에도 간다. 재는 값은 지은 글과 꼭 같다."""
    iid = sd.issue_with_session(conn)
    code, obj, posted = _send_mark_pics(conn, iid, _full_mark(), {f"pic{10 + i}": _JPEG for i in range(12)})
    assert code == 200 and obj["shot"] == "pics", obj
    text = conn.execute("SELECT text FROM issue_session_chat").fetchone()[0]
    # 가장 긴 캡처 줄은 자리 여럿에서 안 쓰는 갈래라 그만큼만 남는다
    room = max(len(t.format(n=12)) for t in sessionchat.SHOT_NOTE.values()) - len(sessionchat.SHOT_NOTE["pics"].format(n=12))
    assert sessionchat.TEXT_MAX < len(text) == sessionchat.mark_text_max(BASE) - room
    assert text in posted[0] and "메" * 200 in posted[0].split("자리 21:")[1]


@pytest.mark.parametrize("kw,why", [({"memo": inbox.MARK_MEMO_MAX + 1}, "메모가 4000자를 넘는다"), ({"n": 13}, "자리는 12곳까지다")])
def test_send_mark_one_over_is_refused_with_the_reason(conn, kw, why):
    iid = sd.issue_with_session(conn)
    code, obj, posted = _send_mark_pics(conn, iid, _full_mark(**kw), None)
    assert (code, obj["error"], posted) == (400, why, [])


def test_send_text_max_is_the_callers_and_others_keep_8000(conn, monkeypatch):
    iid = sd.issue_with_session(conn)
    monkeypatch.setattr(sessionchat, "mark_text_max", lambda base: 20)
    code, obj, posted = _send_mark_pics(conn, iid, _full_mark(memo=5), None)
    assert code == 400 and obj["error"].startswith("글이 20자를 넘는다(") and posted == []
    code, obj = sessionchat.send(conn, iid, {"sid": [tracker.sessions_for(conn, iid)[0]["claude_sid"]], "text": ["가" * 8001]}, [], agents=sd.live(), agents_err="",
                                 agents_all=lambda: ([], ""), resume=lambda *a: (True, ""))
    assert code == 400 and obj["error"] == "글이 8,000자를 넘는다(8,001자)"


def test_send_mark_one_place_on_the_second_screen_captures_that_screen(conn):
    iid = sd.issue_with_session(conn)
    got = []

    def capture(m, url, out, *, pin=""):
        got.append((url, m["vw"], m["vh"]))
        with open(out, "wb") as f:
            f.write(sd.PNG)
        return "spot", ""
    code, obj, posted = _send_mark_pics(conn, iid, _two_screens([{**_places("el", pic=False)[0], "s": 1}]), {}, capture=capture)
    assert code == 200 and got == [(BASE + "/merge", 800, 600)]
    assert f"화면: {BASE}/merge (머지 큐) · 800×600" in posted[0].split("\n")


def test_route_takes_multipart(env, sock, monkeypatch):
    """multipart(그림)와 urlencoded(종전) 둘 다 200 — 그림이 오면 찍지 않는다. urlencoded 상한은 종전 폼 상한이다."""
    from test_inbox import _multipart
    from test_sessionchat_routes import _post
    iid = _issue()
    seen, capture = _cap()
    monkeypatch.setattr(sessionchat, "capture_mark", capture)
    payload = _mark(path=f"/issues/{iid}", memo="그림 보내기", places=_places("el", "el"))
    data, ct = _multipart({"token": "tok", "payload": payload}, [("pic1", "pic1.jpg", _JPEG), ("pic2", "pic2.jpg", _JPEG)])
    with LiveConsole() as c:
        mp = _post(c.base, f"/issues/{iid}/sessionchat/mark", data, ct, True)
        form = _post_form(c.base, f"/issues/{iid}/sessionchat/mark", {"token": "tok", "payload": _mark(path=f"/issues/{iid}")})
    assert mp[0] == 200 and json.loads(mp[2])["shot"] == "pics", mp
    assert form[0] == 200 and json.loads(form[2])["shot"] == "spot", form
    assert len(seen) == 1
    p = f"/issues/{iid}/sessionchat/mark"
    assert console.post_max_bytes(p, "application/x-www-form-urlencoded") == console.MAX_POST_BYTES
    assert console.post_max_bytes(p, ct) == inbox.MARK_MAX_POST


def test_capture_limit_leaves_room_for_the_relay_answer():
    """찍기와 그 뒤의 일(세션 다시 묻기, 소켓에 쓰기)이 중계의 답 시작 한도 안이다 — 넘으면 글이 세션에 갔는데도 화면은 504 를 받는다."""
    assert sessionchat.CAPTURE_TIMEOUT_S + imgcap.SWAP_BUDGET_S + 5 <= relayproto.RESP_HEAD_TIMEOUT      # 찍은 그림을 줄이는 몫까지


def test_run_group_kills_the_whole_process_group_on_timeout(tmp_path):
    """시간이 넘으면 자식만이 아니라 묶음째 죽인다 — capture 는 python → node → chromium 이다(이슈 #1181 리뷰)."""
    pidf = tmp_path / "grandchild.pid"
    script = f"import subprocess,time; p=subprocess.Popen(['sleep','30']); open({str(pidf)!r},'w').write(str(p.pid)); time.sleep(30)"
    with pytest.raises(subprocess.TimeoutExpired):
        sessionchat.run_group([sys.executable, "-c", script], timeout=1.5)
    gpid = int(pidf.read_text())
    import time
    for _ in range(50):
        try:
            os.kill(gpid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        os.kill(gpid, 9)
        pytest.fail("손자 프로세스가 살아 남았다")
    r = sessionchat.run_group([sys.executable, "-c", "import sys; print('o'); print('e', file=sys.stderr); sys.exit(3)"],
                              timeout=10)
    assert (r.returncode, r.stdout, r.stderr) == (3, "o\n", "e\n")


# ── 라우트 ────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _fresh_follows_env(monkeypatch):
    """찍은 뒤 다시 묻는 목록(`console._agents_fresh_or_none`)도 `env` 픽스처가 갈아 끼운 목록을 따른다."""
    monkeypatch.setattr(console, "_agents_fresh_or_none", lambda: console._agents_or_none())


def test_route_is_form_token_json_and_uses_the_console_address(env, sock, monkeypatch):
    """`/issues/<id>/sessionchat/mark` — 틀린 토큰 403 JSON, 맞으면 관제소 주소(요청 Host 가 아니라
    `config.OPS_SVC_BASE`)로 찍고 소켓에 보낸다. 끝 슬래시와 숫자 아닌 번호는 표 밖(404)."""
    iid = _issue()
    seen, capture = _cap()
    monkeypatch.setattr(sessionchat, "capture_mark", capture)
    monkeypatch.setattr(config, "OPS_SVC_BASE", "https://console.example:8097")
    payload = _mark(path=f"/issues/{iid}", memo="찍어 보내기")
    with LiveConsole() as c:
        bad = _post_form(c.base, f"/issues/{iid}/sessionchat/mark", {"token": "x", "payload": payload})
        good = _post_form(c.base, f"/issues/{iid}/sessionchat/mark", {"token": "tok", "payload": payload})
        slash = _post_form(c.base, f"/issues/{iid}/sessionchat/mark/", {"token": "tok", "payload": payload})
    assert bad[0] == 403 and json.loads(bad[2]) == {"error": "토큰 불일치"}
    assert bad[1]["Content-Type"].startswith("application/json")
    code, headers, raw = good
    obj = json.loads(raw)
    assert code == 200 and obj["ok"] and obj["shot"] == "spot", obj
    assert headers["Cache-Control"] == "no-store"
    assert seen[0][0] == f"https://console.example:8097/issues/{iid}"
    assert seen[0][2] == sessionchat.spki_pin(config.TLS_CERT)       # https 면 제 인증서 핀(없으면 "")
    posted = [g["message"]["content"] for g in _wait(sock)]
    assert len(posted) == 1 and "[화면 마킹] 찍어 보내기" in posted[0]
    assert slash[0] == 404


def test_route_without_live_session_is_409(env, sock, monkeypatch):
    env["agents"] = {}
    iid = _issue()
    seen, capture = _cap()
    monkeypatch.setattr(sessionchat, "capture_mark", capture)
    with LiveConsole() as c:
        code, _h, raw = _post_form(c.base, f"/issues/{iid}/sessionchat/mark",
                                   {"token": "tok", "payload": _mark(path=f"/issues/{iid}")})
    assert code == 409 and json.loads(raw)["error"] == sessionchat.MARK_NO_LIVE and seen == []


@pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")
def test_route_really_shoots_its_own_page_without_deadlock(env, sock, monkeypatch):
    """진짜 `capture shot` — 처리 중인 요청이 같은 콘솔의 화면을 불러도(ThreadingHTTPServer) 막히지 않고,
    선택자 자리(머리 면 전환 `nav.faces`)를 찍어 PNG 를 붙인다. 없는 선택자는 뷰포트로 대신 찍는다."""
    from PIL import Image
    iid = _issue()
    with LiveConsole() as c:
        monkeypatch.setattr(config, "OPS_SVC_BASE", c.base)
        res = [_post_form(c.base, f"/issues/{iid}/sessionchat/mark",
                          {"token": "tok", "payload": _mark(path=f"/issues/{iid}", selector=sel,
                                                            vw=1280, vh=800)})
               for sel in ("nav.faces", "#nope-1181")]
    objs = [json.loads(r[2]) for r in res]
    assert [(r[0], o.get("shot")) for r, o in zip(res, objs)] == [(200, "spot"), (200, "fallback")], objs
    conn = tracker.connect()
    try:
        files = tracker.files_for(conn, iid)
    finally:
        conn.close()
    import issue_file
    sizes = [Image.open(issue_file.path_for(iid, f["id"])).size for f in sorted(files, key=lambda f: f["id"])]
    assert len(sizes) == 2 and sizes[0][0] < 1280 and sizes[1] == (1280, 800), sizes


_FLOW_MARK_JS = r"""
import { chromium } from '__PW__';
const [base, target] = [process.argv[2], process.argv[3]];
const out = {};
const b = await chromium.launch();
try {
  const ctx = await b.newContext({ viewport: { width: 1600, height: 1000 } });
  await ctx.addInitScript(() => { try { localStorage.setItem('wd.sfold', 'block stall new'); } catch (e) {} });   // 대기 접이는 펴 둔다(이슈 #20361)
  const page = await ctx.newPage();
  await page.goto(base + '/issues');
  out.keys = await page.$$eval('[data-pane=list] .wf-row[data-key]', (rs) => rs.map((r) => r.getAttribute('data-key')));
  // 판은 부를 때만 선다(이슈 #20145) — 데스크톱은 행 한 번 누름이 그 판을 연다(이슈 #20255)
  const row = `[data-pane=list] .wf-row[data-key="issue-${target}"]`;
  await page.click(row + ' [data-nav-main]');
  await page.waitForSelector(`[data-pane=detail] [data-panel="${target}"] .tk-go`, { state: 'attached', timeout: 15000 });
  await page.keyboard.press('m');
  const t = page.locator(`[data-pane=detail] [data-panel="${target}"] .wf-dt`);
  const bb = await t.boundingBox();
  await page.mouse.click(bb.x + 5, bb.y + bb.height / 2);
  await page.fill('.markbox textarea', '패널 안 제목');
  const [req, resp] = await Promise.all([
    page.waitForRequest((r) => r.url().endsWith(`/issues/${target}/sessionchat/mark`)),
    page.waitForResponse((r) => r.url().endsWith(`/issues/${target}/sessionchat/mark`), { timeout: 90000 }),
    page.click(`.markbox button:has-text("#${target} 세션에 보내기")`),
  ]);
  out.payload = JSON.parse(new URLSearchParams(req.postData()).get('payload'));
  out.resp = await resp.json();
  // 독립 확인 — 같은 주소를 새로 열어 그 선택자가 무엇을 집는지
  const ctx2 = await b.newContext({ viewport: { width: 1600, height: 1000 } });
  await ctx2.addInitScript(() => { try { localStorage.setItem('wd.sfold', 'block stall new'); } catch (e) {} });
  const p2 = await ctx2.newPage();
  await p2.goto(base + out.payload.path);
  const loc = p2.locator(out.payload.selector).first();
  try {
    await loc.waitFor({ state: 'visible', timeout: 15000 });
    out.again = { text: await loc.innerText(), box: await loc.boundingBox() };
  } catch (e) { out.again = { err: e.message.split('\n')[0] }; }
  out.again.url = p2.url();
  out.again.panel = await p2.$eval('[data-pane=detail] [data-panel]', (e) => e.getAttribute('data-panel')).catch(() => null);
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")
def test_flow_panel_mark_of_a_non_first_row_shoots_that_issue_or_falls_back(env, sock, monkeypatch, tmp_path):
    """흐름 화면(이슈 #1181 리뷰 I1) — 첫 행이 아닌 이슈의 패널 안 제목을 찍어 「이 이슈 세션에 보내기」. 새로 연 화면은
    `#sel=issue-<번호>` 로 그 이슈의 패널을 열고, 선택자는 그 패널 아래로 묶여 있어 찍힌 PNG 는 그 이슈의 제목이다
    (spot). 해시가 없는 주소(판이 닫힌 채 열린다)로 같은 선택자를 보내면 뷰포트로 물러선다
    (fallback)."""
    from PIL import Image
    import issue_file
    conn = tracker.connect()
    try:
        first = tracker.create(conn, "앞 이슈 FIRSTROW", size="S")
        tracker.add_session(conn, first, f"i{first}x1", claude_sid=sd.SID2, bg_id="ffff0000")
        target = tracker.create(conn, "뒤 이슈 TARGETROW", size="S")
        tracker.add_session(conn, target, f"i{target}x1", claude_sid=sd.SID, bg_id=sd.BG)
        tracker.reorder(conn, [first, target])
        tracker.setting_set(conn, "mark.shot", "off")   # 서버 찍기 길을 잰다 — 브라우저 그림 길은 test_mark_multi_js·tests/live/mark-multi.mjs(이슈 #20485 판 2)
        conn.commit()
    finally:
        conn.close()
    monkeypatch.setattr(ui, "_page_token", lambda: "tok")        # 마킹 토글의 data-token(env 의 토큰과 같게)
    js = tmp_path / "flowmark.mjs"
    js.write_text(_FLOW_MARK_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    with LiveConsole() as c:
        monkeypatch.setattr(config, "OPS_SVC_BASE", c.base)
        r = subprocess.run(["node", str(js), c.base, str(target)], capture_output=True, text=True, timeout=180)
        assert r.returncode == 0, r.stderr
        out = json.loads(r.stdout.strip().splitlines()[-1])
        # 같은 선택자를 해시 없는 주소로 — 판이 닫힌 화면
        miss = _post_form(c.base, f"/issues/{target}/sessionchat/mark", {"token": "tok", "payload": json.dumps(
            {**out["payload"], "path": "/issues"}, ensure_ascii=False)})
    keys = out["keys"]
    assert keys.index(f"issue-{target}") > 0, keys
    assert out["payload"]["path"] == f"/issues#sel=issue-{target}"
    assert out["payload"]["selector"].startswith(f'[data-pane=detail] [data-panel="{target}"] ')
    assert out["resp"].get("ok") and out["resp"].get("shot") == "spot", out["resp"]
    assert out["again"]["panel"] == str(target) and "TARGETROW" in out["again"]["text"], out["again"]
    conn = tracker.connect()
    try:
        files = sorted(tracker.files_for(conn, target), key=lambda f: f["id"])
    finally:
        conn.close()
    w, h = Image.open(issue_file.path_for(target, files[0]["id"])).size
    bw, bh = out["again"]["box"]["width"], out["again"]["box"]["height"]
    assert abs(w - bw) <= 1 and abs(h - bh) <= 1, ((w, h), out["again"]["box"])
    assert miss[0] == 200 and json.loads(miss[2])["shot"] == "fallback", miss


_FLOW_SWITCH_JS = r"""
import { chromium } from '__PW__';
const [base, first, target, dead] = process.argv.slice(2);
const out = {};
const b = await chromium.launch();
try {
  const ctx = await b.newContext({ viewport: { width: 1524, height: 1000 } });
  /* 대기 행은 접이(기본 접힘) 안에 서니 기기 기억으로 펴 둔다(이슈 #20361 작업 5) */
  await ctx.addInitScript(() => { try { localStorage.setItem('wd.sfold', 'block stall new'); } catch (e) {} });
  const page = await ctx.newPage();
  const sent = [];
  // 실제로 보내지 않는다 — 요청 주소만 적고 가짜 성공을 돌려준다
  await page.route('**/sessionchat/mark', (r) => { sent.push(new URL(r.request().url()).pathname);
    return r.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true,"note":"가짜 보냄"}' }); });
  const label = () => page.$$eval('.markbox .btns button', (bs) => bs.filter((x) => getComputedStyle(x).display !== 'none' && x.getBoundingClientRect().width > 0).map((x) => x.textContent));
  async function run(row) {
    await page.goto(base + '/issues');
    const R = (n) => `[data-pane=list] .wf-row[data-key="issue-${n}"]`;
    await page.click(R(first) + ' [data-nav-main]');
    await page.waitForSelector(`[data-pane=detail] [data-panel="${first}"]`, { timeout: 15000 });
    await page.keyboard.press('m');
    // 마우스를 먼저 올려 두지 않고 곧바로 그 행을 누른다(재현 그대로)
    const bb = await page.locator(R(row)).boundingBox();
    await page.mouse.click(bb.x + bb.width / 2, bb.y + bb.height / 2);
    await page.waitForSelector('.markbox');
    const atOpen = await label();
    // 상자가 열린 뒤 패널을 그 행으로 바꾼다 — 마킹 중 누름은 막히고 올려 놓기로는 고르지 않으므로(이슈 #20090) 키보드 포커스로
    await page.keyboard.press('Shift');
    await page.focus(`[data-pane=list] .wf-row[data-key="issue-${row}"] a[data-nav-main]`);
    await page.waitForSelector(`[data-pane=detail] [data-panel="${row}"]`, { timeout: 15000 });
    await page.waitForTimeout(300);
    return { atOpen, afterSwap: await label() };
  }
  out.live = await run(target);
  await page.fill('.markbox textarea', '곧바로 누른 행');
  await page.click('.markbox .btns button:nth-child(2)');       // 「담기」 다음 단추 — 세션 갈래
  await page.waitForTimeout(500);
  out.live.sent = sent.slice();
  out.dead = await run(dead);
  out.dead.sent = sent.length - out.live.sent.length;
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")
def test_flow_mark_sends_to_the_issue_now_in_the_panel_not_the_one_at_open(env, sock, monkeypatch, tmp_path):
    """흐름 화면에서 마킹을 켜고 다른 행을 곧바로 누르면(이슈 #1232) 상자가 먼저 열리고, 패널은 그 뒤에 바뀔 수 있다(키보드
    포커스 — 올려 놓기로는 고르지 않는다, 이슈 #20090). 단추 글은
    대상 번호를 보이고 패널을 따라 바뀌며, 보내기는 누르는 순간의 패널 이슈로 간다. 산 세션이 없는 이슈로 바뀌면 단추가
    걷힌다. 요청은 가로채 실제로 보내지 않는다."""
    conn = tracker.connect()
    try:
        first = tracker.create(conn, "앞 이슈", size="S")
        tracker.add_session(conn, first, f"i{first}x1", claude_sid=sd.SID2, bg_id="ffff0000")
        target = tracker.create(conn, "산 세션 이슈", size="S")
        tracker.add_session(conn, target, f"i{target}x1", claude_sid=sd.SID, bg_id=sd.BG)
        dead = tracker.create(conn, "세션 없는 이슈", size="S")
        tracker.reorder(conn, [first, target, dead])
        tracker.setting_set(conn, "mark.shot", "off")   # 서버 찍기 길을 잰다 — 브라우저 그림 길은 test_mark_multi_js·tests/live/mark-multi.mjs(이슈 #20485 판 2)
        conn.commit()
    finally:
        conn.close()
    env["agents"] = {**sd.live(), **sd.live(sid=sd.SID2, bg="ffff0000")}
    monkeypatch.setattr(ui, "_page_token", lambda: "tok")
    js = tmp_path / "flowswitch.mjs"
    js.write_text(_FLOW_SWITCH_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    with LiveConsole() as c:
        r = subprocess.run(["node", str(js), c.base, str(first), str(target), str(dead)],
                           capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["live"]["sent"] == [f"/issues/{target}/sessionchat/mark"], out
    assert out["live"]["afterSwap"] == ["담기", f"#{target} 세션에 보내기", "버리기"], out
    assert out["dead"]["afterSwap"] == ["담기", "버리기"] and out["dead"]["sent"] == 0, out


# ── web/mark.js ────────────────────────────────────────────────

_MARK_HARNESS = r"""
/* 그림을 실으면 FormData 로 보낸다(이슈 #20485 판 2) — 이 하네스의 길(설정 응답 전 = 찍지 않음)은 urlencoded 다 */
if (typeof FormData === 'undefined') globalThis.FormData = function(){ this.parts = []; this.append = function(k, v, f){ this.parts.push([k, v, f]); }; };
function El(tag){
  var me = this;
  this.tagName = tag; this.nodeType = 1; this.children = []; this.listeners = {}; this.style = {}; this.dataset = {};
  this.attrs = {}; this.className = ''; this.textContent = ''; this.parentElement = null; this.id = '';
  this.value = ''; this.disabled = false; this.hidden = false; this.cls = {}; this.qs = {}; this.offsetHeight = 120; this.offsetWidth = 320;
  this.classList = {toggle: function(c, v){ me.cls[c] = v === undefined ? !me.cls[c] : !!v; },
                    contains: function(c){ return !!me.cls[c]; },
                    add: function(c){ me.cls[c] = true; }, remove: function(c){ delete me.cls[c]; }};
}
El.prototype.addEventListener = function(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); };
El.prototype.appendChild = function(c){ this.children.push(c); c.parentElement = this; return c; };
El.prototype.insertBefore = function(c, r){ c.remove(); var i = r ? this.children.indexOf(r) : -1; this.children.splice(i < 0 ? this.children.length : i, 0, c); c.parentElement = this; return c; };
El.prototype.remove = function(){ var p = this.parentElement; if (p) p.children = p.children.filter(function(x){ return x !== this; }, this); };
El.prototype.setAttribute = function(k, v){ this.attrs[k] = String(v); };
El.prototype.getAttribute = function(k){ return k in this.attrs ? this.attrs[k] : null; };
El.prototype.removeAttribute = function(k){ delete this.attrs[k]; };
El.prototype.querySelector = function(s){
  if (this.qs[s]) return this.qs[s];
  var m = /^\.([\w-]+)$/.exec(s); if (!m) return null;
  var st = this.children.slice();
  while (st.length) { var c = st.shift(); if ((' ' + c.className + ' ').indexOf(' ' + m[1] + ' ') >= 0) return c; st = st.concat(c.children); }
  return null;
};
El.prototype.closest = function(s){
  for (var e = this; e; e = e.parentElement) {
    if (s === '[hidden]' && e.hidden) return e;
    if (/^\.markui,\.topmark,/.test(s) && /(^| )(markui|topmark)( |$)/.test(e.className)) return e;
    if (s === '[data-pane=detail] [data-panel]' && e.getAttribute('data-panel') !== null) {
      for (var a = e.parentElement; a; a = a.parentElement) if (a.getAttribute('data-pane') === 'detail') return e;
    }
  }
  return null;
};
El.prototype.getBoundingClientRect = function(){ return {left: 10, top: 20, width: 100, height: 30, right: 110, bottom: 50}; };
El.prototype.focus = function(){};
El.prototype.click = function(){ (this.listeners.click || []).forEach(function(f){ f({preventDefault: function(){}, stopPropagation: function(){}}); }); };
function flush(){ return new Promise(function(r){ setImmediate(r); }).then(function(){ return new Promise(function(r){ setImmediate(r); }); }); }
function boot(o){
  var W = {calls: [], timers: []};
  var body = new El('BODY'), html = new El('HTML'), tog = new El('A');
  tog.className = 'topmark'; tog.dataset.token = 'tok';
  var doc = {readyState: 'complete', body: body, documentElement: html, listeners: {}, ids: {}, qs: {'.topmark': tog},
    querySelector: function(s){ return this.qs[s] || null; },
    getElementById: function(id){ return this.ids[id] || null; },
    addEventListener: El.prototype.addEventListener,
    createElement: function(t){ return new El(t.toUpperCase()); },
    elementFromPoint: function(){ return W.target; }};
  var root = new El('DIV'); root.dataset.iid = o.rootIid || '7'; root.dataset.live = o.live ? '1' : '0';
  if (o.full) doc.ids.sessionchat = root;                       /* 대화 면 뿌리 */
  if (o.faces) doc.qs['nav.faces[data-iid]'] = root;             /* 정보 면 머리 면 전환 */
  if (o.panel) {
    var aside = new El('ASIDE'), pn = new El('DIV'); aside.hidden = !!o.paneHidden; aside.attrs['data-pane'] = 'detail';
    body.appendChild(aside); aside.appendChild(pn); pn.attrs['data-panel'] = o.panel; pn.qs['.tk-go[data-iid]'] = root;
    doc.qs['[data-pane=detail] [data-panel]'] = pn;
  }
  W.target = new El('BUTTON'); W.target.className = 'btn'; W.target.innerText = '고칠 단추';
  (o.inPanel ? doc.qs['[data-pane=detail] [data-panel]'] : body).appendChild(W.target);
  function fetch(url, opt){ return new Promise(function(res){ W.calls.push({url: url, o: opt || {}, res: res}); }); }
  W.reply = function(c, status, obj){ c.res({ok: status >= 200 && status < 300, status: status, json: function(){ return Promise.resolve(obj); }}); };
  W.doc = doc; W.body = body; W.tog = tog;
  W.box = function(){ return body.children.filter(function(c){ return /markbox/.test(c.className); })[0] || null; };
  W.bar = function(){ return body.children.filter(function(c){ return /markbar/.test(c.className); })[0] || null; };
  new Function('document', 'window', 'location', 'fetch', 'setTimeout', 'clearTimeout', SRC)(
    doc, {innerWidth: 1600, innerHeight: 900, addEventListener: function(){}}, {pathname: o.path, search: o.search || ''}, fetch,
    function(f, ms){ W.timers.push({f: f, ms: ms}); return W.timers.length; }, function(){});
  W.open = function(){
    W.tog.click();
    (doc.listeners.click || []).forEach(function(f){ f({target: W.target, clientX: 1, clientY: 1,
      preventDefault: function(){}, stopPropagation: function(){}}); });
    var b = W.box(); return b ? b.querySelector('.btns').children.filter(function(x){ return !x.hidden; })
      .map(function(x){ return [x.textContent, x.className]; }) : null;
  };
  return W;
}
"""


MARK_SRC = ui.MARK_STORE_JS + "\n;\n" + ui.MARK_JS          # 셸과 별도 창이 싣는 차례 그대로(이슈 #20568)


def _mark_js(scenario):
    return _node(f"var SRC = {json.dumps(MARK_SRC)};\n" + _MARK_HARNESS
                 + "(async function(){\n" + scenario + "\n})().then(function(r){"
                   "console.log(JSON.stringify(r)); }, function(e){ console.error(e && e.stack || e);"
                   " process.exit(3); });")


def test_mark_js_offers_the_session_branch_only_on_a_live_issue_screen():
    got = _mark_js(r"""
      var r = {};
      r.full = boot({path: '/issues/7/talk', full: true, live: true}).open();
      r.fullDead = boot({path: '/issues/7/talk', full: true, live: false}).open();
      r.info = boot({path: '/issues/7', faces: true, live: true}).open();
      r.infoDead = boot({path: '/issues/7/', faces: true, live: false}).open();
      r.talkInfo = boot({path: '/issues/7/talk/', faces: true, live: true}).open();
      r.panel = boot({path: '/issues', panel: '7', live: true}).open();
      r.panelHidden = boot({path: '/issues', panel: '7', live: true, paneHidden: true}).open();
      r.noPanel = boot({path: '/issues', live: true}).open();
      r.otherIssue = boot({path: '/issues/8', full: true, live: true}).open();
      r.otherScreen = boot({path: '/inbox', full: true, live: true}).open();
      return r;
    """)
    with_branch = [["담기", "btn sm"], ["#7 세션에 보내기", "btn sm ghost"], ["버리기", "btn sm ghost"]]
    plain = [["담기", "btn sm"], ["버리기", "btn sm ghost"]]
    assert got["full"] == with_branch and got["panel"] == with_branch
    assert got["info"] == with_branch and got["talkInfo"] == with_branch
    for k in ("fullDead", "infoDead", "panelHidden", "noPanel", "otherIssue", "otherScreen"):
        assert got[k] == plain, k


def test_mark_js_session_branch_posts_the_mark_and_reports_back():
    got = _mark_js(r"""
      var w = boot({path: '/issues', search: '?view=flow', panel: '7', live: true}), r = {};
      w.open();
      var box = w.box(), ta = box.querySelector('.markmemo'), row = box.querySelector('.btns'), toS = row.children[1], save = row.children[0];
      toS.click();
      r.empty = [box.querySelector('.markerr').textContent, w.calls.length];       // 빈 메모는 서버에 안 간다(GET 알약 하나뿐)
      ta.value = '여기 겹친다 M1181';
      toS.click();
      var c = w.calls[w.calls.length - 1];
      var q = {}; c.o.body.split('&').forEach(function(kv){ var p = kv.split('='); q[p[0]] = decodeURIComponent(p[1]); });
      r.post = [c.url, c.o.method, q.token, JSON.parse(q.payload)];
      r.busy = [toS.textContent, toS.disabled, save.disabled];
      w.reply(c, 409, {error: '이 이슈에 산 세션이 없다'}); await flush();
      r.failed = [w.box() !== null, box.querySelector('.markerr').textContent, toS.textContent, toS.disabled, save.disabled];
      toS.click(); c = w.calls[w.calls.length - 1];
      w.reply(c, 200, {ok: true, shot: 'spot', note: '세션에 보냈다 — 그 자리를 찍어 붙였다'}); await flush();
      r.done = [w.box() === null, w.bar().children[0].textContent];
      return r;
    """)
    assert got["empty"] == ["메모를 한 줄 적어라", 1]
    url, method, token, payload = got["post"]
    assert (url, method, token) == ("/issues/7/sessionchat/mark", "POST", "tok")
    assert payload["path"] == "/issues?view=flow" and payload["memo"] == "여기 겹친다 M1181"
    assert payload["selector"] and payload["excerpt"] == "고칠 단추"
    assert payload["vw"] == 1600 and payload["rect"] == {"x": 10, "y": 20, "w": 100, "h": 30}
    assert got["busy"] == ["찍어서 보내는 중…", True, True]
    assert got["failed"] == [True, "이 이슈에 산 세션이 없다", "#7 세션에 보내기", False, False]
    assert got["done"] == [True, "세션에 보냈다 — 그 자리를 찍어 붙였다"]


def test_mark_js_rereads_the_target_when_sending():
    """보낼 때 대상을 다시 읽는다(이슈 #1232) — 상자를 연 뒤 산 세션이 사라졌으면 보내지 않고 단추를 거두며 안내한다.
    패널 안 자리는 패널이 다른 이슈로 바뀌면 그 이슈 세션으로 보내지 않는다."""
    got = _mark_js(r"""
      var r = {};
      var w = boot({path: '/issues/7', full: true, live: true}); w.open();
      var box = w.box(), toS = box.querySelector('.btns').children[1];
      box.querySelector('.markmemo').value = '연 뒤 세션이 멈췄다';
      w.doc.ids.sessionchat.dataset.live = '0';
      toS.click();
      r.dead = [w.calls.length, toS.hidden, box.querySelector('.markerr').textContent];
      var v = boot({path: '/issues', panel: '8', live: true, rootIid: '8', inPanel: true}); v.open();
      var b2 = v.box(), t2 = b2.querySelector('.btns').children[1];
      b2.querySelector('.markmemo').value = '패널이 바뀌었다';
      var pn = v.doc.qs['[data-pane=detail] [data-panel]'], other = {getAttribute: function(k){ return k === 'data-panel' ? '9' : null; },
        closest: function(){ return null; }, querySelector: function(){ return {dataset: {iid: '9', live: '1'}}; }};
      v.doc.qs['[data-pane=detail] [data-panel]'] = other;
      t2.click();
      r.swapped = [v.calls.length, t2.hidden, b2.querySelector('.markerr').textContent, pn.getAttribute('data-panel')];
      return r;
    """)
    note = "이 화면 이슈에 산 세션이 없어 보내지 못했다 — 「담기」로 인박스에 담아라"
    assert got["dead"] == [1, True, note]                  # GET 알약 하나뿐 — POST 없음
    assert got["swapped"] == [1, True, note, "8"]


def test_mark_js_mark_inside_the_flow_panel_is_scoped_to_that_issue():
    """흐름 화면 상세 패널 안 자리(이슈 #1181 리뷰 I1) — 선택자는 그 패널 뿌리 아래로 묶이고, 화면 주소는 그 행의 패널을
    여는 해시 `#sel=issue-<번호>` 를 싣는다. 새로 연 화면에 다른 이슈의 패널이 열려도 그 패널 요소를 집지 않는다. 패널 밖
    자리는 종전 그대로다."""
    got = _mark_js(r"""
      async function post(o){
        var w = boot(o); w.open();
        var box = w.box(); box.querySelector('.markmemo').value = '패널 안';
        box.querySelector('.btns').children[o.live ? 1 : 0].click();
        var c = w.calls[w.calls.length - 1], q = {};
        c.o.body.split('&').forEach(function(kv){ var p = kv.split('='); q[p[0]] = decodeURIComponent(p[1]); });
        return [c.url, JSON.parse(q.payload).path, JSON.parse(q.payload).selector];
      }
      return {inPanel: await post({path: '/issues', panel: '8', live: true, rootIid: '8', inPanel: true}),
              save: await post({path: '/issues', panel: '8', live: false, rootIid: '8', inPanel: true}),
              outside: await post({path: '/issues', panel: '8', live: true, rootIid: '8'})};
    """)
    assert got["inPanel"] == ["/issues/8/sessionchat/mark", "/issues#sel=issue-8",
                              '[data-pane=detail] [data-panel="8"] button.btn:nth-child(1)']
    assert got["save"] == ["/inbox/mark", "/issues#sel=issue-8",
                           '[data-pane=detail] [data-panel="8"] button.btn:nth-child(1)']
    assert got["outside"][1] == "/issues" and not got["outside"][2].startswith("[data-pane")
