"""나뉜 녹음 합치기의 라우트, 이어진 녹음 알림, 5분 일(이슈 #20811). 회의와 사람은 모두 지어낸 것이다."""
import hashlib
import json
import os
import sys
import time

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))

import pytest  # noqa: E402

import apprec  # noqa: E402
import audiofind  # noqa: E402
import config  # noqa: E402
import console  # noqa: E402
import defaults  # noqa: E402
import join  # noqa: E402
import joinroute  # noqa: E402
import meetings  # noqa: E402
import notify  # noqa: E402
import recdoor  # noqa: E402
import reply  # noqa: E402
import tick  # noqa: E402
import tracker  # noqa: E402
from helpers import LiveConsole  # noqa: E402

TOKEN = "join-route-token"
ATS = {"팀회의1": "130900", "팀회의2": "140300", "팀회의3": "144000"}
SECS = {"팀회의1": 47 * 60, "팀회의2": 35 * 60, "팀회의3": 13 * 60}
K1, K2, K3 = (f"261229_{at}" for at in ATS.values())


@pytest.fixture(autouse=True)
def launched(monkeypatch):
    calls = []
    monkeypatch.setattr(meetings, "launch", lambda mid: (calls.append(mid), meetings._record_run(mid, (f"run-{mid}", 0, ""))))
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: {f"run-{m}" for m in calls})
    monkeypatch.setattr(recdoor, "wake", lambda: None)
    return calls


@pytest.fixture(autouse=True)
def sounds(monkeypatch):
    """소리의 길이 — 받은 파일의 글이 녹음 이름이다."""
    def seconds(p):
        with open(p, encoding="utf-8") as f:
            return float(SECS[f.read()])
    monkeypatch.setattr(audiofind, "seconds", seconds)


@pytest.fixture
def sent(monkeypatch):
    got = []
    monkeypatch.setattr(notify, "emit_detail", lambda kind, title, **kw: got.append(dict(kw, kind=kind, title=title)) or (True, ""))
    return got


@pytest.fixture
def web(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    with LiveConsole() as lc:
        def post(path, **fields):
            return lc.post(path, fields, token=TOKEN)
        post.console = lc
        yield post


def body(name, **over):
    data = name.encode()
    return {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "name": f"{name}.m4a", "title": name, "kind": "meeting",
            "src": "voice", "at": f"261229_{ATS[name]}", **over}


def send(name, measure=True, **over):
    rid = apprec.new(body(name, **over), "phone-1")["id"]
    apprec.part(rid, 0, name.encode())
    if measure:
        joinroute.arrived(rid)
    return rid


def text(rid):
    n = SECS[apprec.load(rid)["title"]] // 60
    assert recdoor.handle_text(rid, {"text": [f"00:00\n첫 말\n{n:02d}:00\n끝 말\n"]})[0] == 302
    return apprec.load(rid)["doc"].partition("/")[2]


def put(key, value):
    c = tracker.connect()
    try:
        defaults.put(c, key, value)
        c.commit()
    finally:
        c.close()


# ── 길이 재기와 알림 ───────────────────────────────────────────────────────

def test_the_phone_is_answered_before_the_length_is_measured(monkeypatch, sent):
    later = []
    monkeypatch.setattr(recdoor, "_spawn", later.append)
    rids = []
    for name in ("팀회의1", "팀회의2"):
        code, item = recdoor.Door.call("new", body(name), {}, "phone-1")
        code, item = recdoor.Door.call("part", name.encode(), {"id": item["id"], "off": "0"}, "phone-1")
        assert (code, item["got"]) == (200, item["size"]) and apprec.load(item["id"])["state"] == "queued" and "secs" not in apprec.load(item["id"])
        rids.append(item["id"])
    assert len(later) == 2 and sent == []
    [run() for run in later]
    assert [apprec.load(r)["secs"] for r in rids] == [2820.0, 2100.0]
    assert {n["dedup"] for n in sent} == {f"meetjoin:{K1}:{K2}"}


def test_the_second_recording_is_told_once_and_quietly(sent):
    send("팀회의1")
    assert sent == []
    rid = send("팀회의2")
    (note,) = sent
    assert (note["kind"], note["lane"], note["title"]) == ("other", "result", "이어진 녹음 같다 — 팀회의1 · 팀회의2")
    assert note["body"] == "하나로 받으면 회의록이 하나가 된다. 안 눌러도 된다"
    assert note["url"] == config.OPS_SVC_BASE + "/meetings#rec" and note["dedup"] == f"meetjoin:{K1}:{K2}"
    joinroute.arrived(rid)
    assert {n["dedup"] for n in sent} == {f"meetjoin:{K1}:{K2}"}        # 되풀이는 알림의 dedup 이 막는다


def test_the_earlier_one_arriving_last_is_the_same_notice(sent):
    send("팀회의2"), send("팀회의1")
    assert [n["dedup"] for n in sent] == [f"meetjoin:{K1}:{K2}"]


def test_the_third_is_told_with_the_whole_line(sent):
    [send(n) for n in ATS]
    assert [(n["title"], n["dedup"]) for n in sent[1:]] == [("이어진 녹음 같다 — 팀회의1 외 2", f"meetjoin:{K2}:{K3}")]


def test_the_phone_gets_it_once(monkeypatch):
    out = []
    monkeypatch.setattr(notify, "_dispatch", lambda note: (out.append(note["title"]), True)[1])
    send("팀회의1")
    rid = send("팀회의2")
    joinroute.arrived(rid)
    assert out == ["결과 · 이어진 녹음 같다 — 팀회의1 · 팀회의2"]


@pytest.mark.parametrize("how", ["off", "gap", "grouped", "text", "apart", "memo"])
def test_no_notice_when_there_is_nothing_to_ask(sent, how):
    a = send("팀회의1")
    b = send("팀회의2", measure=False, kind="memo" if how == "memo" else "meeting")
    if how == "off":
        put("meetings.join_notify", "0")
    elif how == "gap":
        put("meetings.join_gap", "off")
    elif how == "grouped":
        apprec.group([a, b])
    elif how == "text":
        text(a), text(b)
    elif how == "apart":
        join.keep_apart([K1, K2])
    joinroute.arrived(b)
    assert sent == []


def test_the_first_being_a_meeting_already_is_still_told(sent):
    text(send("팀회의1"))
    send("팀회의2")
    assert len(sent) == 1


def test_a_pair_that_cannot_be_grouped_is_not_told(sent):
    meetings.create_meeting("00:00\n말\n47:00\n끝\n", "팀회의1", "audio", orig_name=f"팀회의1_{K1}.m4a")
    send("팀회의2")
    assert len(join.offers()) == 1 and sent == []


def _left_out(name, got=False):
    """팀회의1 과 `name` 을 하나로 받기로 했는데 `name` 이 글이 안 돼 온 것만으로 정리한 꼴 → `name` 의 녹음 번호. `got` 이면 다 닿았다."""
    a = send("팀회의1")
    x = send(name) if got else apprec.new(body(name), "phone-1")["id"]
    gid = apprec.group([a, x])
    text(a)
    join.settle(gid, force=True)
    return x


def test_a_recording_left_out_of_a_finished_group_is_not_told_when_it_arrives(sent):
    """빠진 것은 회의록 머리가 묻는다 — 뒤늦게 닿아도 「이어진 녹음」 알림을 또 내지 않는다."""
    x = _left_out("팀회의2")
    sent.clear()
    apprec.part(x, 0, "팀회의2".encode())
    joinroute.arrived(x)
    assert sent == [] and join.offers() == []


def test_a_left_out_recording_does_not_bridge_two_that_are_far_apart(sent):
    """빠진 녹음을 건너 44분 떨어진 둘은 이어진 것이 아니다."""
    _left_out("팀회의2", got=True)
    sent.clear()
    send("팀회의3")
    assert sent == [] and join.offers() == []


def test_a_failure_while_measuring_stays_quiet(monkeypatch, capsys):
    rid = send("팀회의1", measure=False)
    monkeypatch.setattr(audiofind, "seconds", lambda p: (_ for _ in ()).throw(OSError("팀회의1")))
    joinroute.arrived(rid)
    err = capsys.readouterr().err
    assert "OSError" in err and "팀회의1" not in err


def test_a_notice_that_failed_is_judged_again(sent, monkeypatch, capsys):
    a = send("팀회의1")
    with monkeypatch.context() as m:
        m.setattr(join, "offers", lambda days=None: (_ for _ in ()).throw(OSError("팀회의2")))
        b = send("팀회의2")
    assert sent == [] and apprec.load(b)["secs"] == 2100.0 and "OSError" in capsys.readouterr().err
    for rid in (a, b):
        apprec._save(apprec.load(rid), time.time() - 120)
    joinroute.sweep(time.time())
    assert [n["dedup"] for n in sent] == [f"meetjoin:{K1}:{K2}"]
    for rid in (a, b):
        apprec._save(apprec.load(rid), time.time() - 120)
    joinroute.sweep(time.time())
    assert len(sent) == 1                               # 본 것은 다시 보지 않는다


# ── 라우트 ──────────────────────────────────────────────────────────────

def test_the_table_knows_the_join_addresses():
    get, post = console.GET_ROUTES.resolve, console.POST_ROUTES.resolve
    assert get("GET", "/meetings/join").name == "meetings:/meetings/join"
    for tail in ("", "/apart", "/rec", "/settle"):
        assert post("POST", "/meetings/join" + tail).name == "meetings:/meetings/join" + tail
    assert post("POST", "/meetings/join/settle").resp == "json"
    for tail in ("/unjoin", "/rejoin", "/now"):
        assert post("POST", f"/meetings/20260101-000000{tail}").name == "/meetings/<id>/unjoin"
        assert post("POST", f"/meetings/rec/{'a' * 32}{tail}") is None
    assert meetings.ID_RE.match("join") is None


def test_every_join_post_checks_the_token(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    with LiveConsole() as lc:
        for path in ("/meetings/join", "/meetings/join/apart", "/meetings/join/rec", "/meetings/join/settle",
                     "/meetings/20260101-000000/unjoin", "/meetings/20260101-000000/rejoin", "/meetings/20260101-000000/now"):
            assert lc.post(path, {"x": "1"})[0] == 403, path


def test_confirm_join_undo_redo(web, launched):
    mids = [text(send("팀회의1")), text(send("팀회의2"))]
    code, html = web.console.get(f"/meetings/join?m={mids[0]}&m={mids[1]}")
    assert code == 200 and "팀회의1" in html and html.count('name="m"') == 2 and 'action="/meetings/join"' in html
    code, loc, _ = web("/meetings/join", m=mids, order=f"{mids[1]},{mids[0]}")
    joined = next(iter(m["id"] for m in meetings.shown_meetings()))
    assert (code, loc) == (302, f"/meetings/{joined}#join")
    assert [p["mid"] for p in join.load(joined)["parts"]] == mids[::-1] and launched[-1] == joined
    assert web(f"/meetings/{joined}/unjoin")[:2] == (302, f"/meetings/{joined}") and join.load(joined)["undone"]
    assert web(f"/meetings/{joined}/rejoin")[:2] == (302, f"/meetings/{joined}") and not join.load(joined)["undone"]
    assert web(f"/meetings/{mids[0]}/unjoin")[0] == 404


def test_a_refused_join_says_why_on_the_same_screen(web, monkeypatch):
    mids = [text(send("팀회의1")), text(send("팀회의2"))]
    monkeypatch.setattr(reply, "running", lambda mid: True)
    code, _loc, html = web("/meetings/join", m=mids)
    assert code == 409 and "회신 초안을 쓰는 중" in html and html.count('name="m"') == 2
    assert web("/meetings/join", m=[mids[0], '"><b>x'])[0] == 404
    assert web("/meetings/join")[0] == 409 and web.console.get("/meetings/join")[0] == 200


def test_receive_as_one_then_undo_it(web, launched):
    a, b = send("팀회의1"), send("팀회의2")
    assert web("/meetings/join/rec", r=[a, b])[:2] == (302, "/meetings#rec")
    gid = apprec.load(a)["join"]
    assert len(apprec.grouped(gid)) == 2
    mid = text(a)
    assert web("/meetings/join/rec", r=[a, b], off="1")[:2] == (302, "/meetings#rec")
    assert apprec.grouped(gid) == [] and launched == [mid]
    assert web("/meetings/join/rec", r=[a, "f" * 32])[0] == 404 and web("/meetings/join/rec")[0] == 400


def test_now_goes_where_the_text_went(web, launched, monkeypatch):
    a, b, c = (send(n) for n in ATS)
    apprec.group([a, b, c])
    first = text(a)
    assert web(f"/meetings/{first}/now")[:2] == (302, f"/meetings/{first}") and launched == [first]
    apprec.group([a, b, c])
    second = text(b)
    assert launched == [first]
    meetings._write_meta(first, {**meetings.load_meta(first), "status": "완료"})
    monkeypatch.setattr(reply, "running", lambda mid: True)
    code, _loc, html = web(f"/meetings/{second}/now")
    assert code == 409 and "회신 초안" in html
    monkeypatch.setattr(reply, "running", lambda mid: False)
    code, loc, _ = web(f"/meetings/{second}/now")
    joined = join.parent(second)
    assert joined and (code, loc) == (302, f"/meetings/{joined}#join") and launched == [first, joined]
    assert web(f"/meetings/{second}/now")[:2] == (302, f"/meetings/{joined}#join") and launched == [first, joined]


def test_now_stays_on_a_meeting_that_was_not_joined(web, launched, monkeypatch):
    monkeypatch.setattr(join, "MAX_SECS", 3600)
    a, b, c = (send(n) for n in ATS)
    apprec.group([a, b, c])
    first, second = text(a), text(b)
    assert web(f"/meetings/{second}/now")[:2] == (302, f"/meetings/{second}") and launched == [first, second]


def test_apart_returns_with_the_keys_it_kept(web):
    pair = f"?apart={K1},{K2}"
    assert web("/meetings/join/apart", k=[K1, K2])[:2] == (302, f"/meetings{pair}#rec")
    assert join.kept() == {frozenset((K1, K2))}
    assert web("/meetings/join/apart", k=[K1, K2], next="list")[:2] == (302, f"/meetings{pair}")
    mid = "20261229-150000-a"
    assert web("/meetings/join/apart", k=[K1, "<x>", K2], at=mid)[:2] == (302, f"/meetings/{mid}{pair}")
    for bad in ("//evil.example", "https://evil.example", "../x"):
        assert web("/meetings/join/apart", k=[K1, K2], at=bad, next=bad)[:2] == (302, f"/meetings{pair}#rec")
    assert web("/meetings/join/apart", k=[K1, K2], off="1", at=mid)[:2] == (302, f"/meetings/{mid}") and join.kept() == set()
    assert web("/meetings/join/apart", k=[K1, "x"])[0] == 400


# ── 5분 일 ─────────────────────────────────────────────────────────────

def test_the_tick_hands_finished_groups_to_the_console(web, launched, monkeypatch):
    assert dict(tick.TICKS).get("meeting_join") is joinroute.sweep
    monkeypatch.setattr(config, "cli_token", lambda: (TOKEN, web.console.base))
    a, b = send("팀회의1"), send("팀회의2")
    apprec.group([a, b])
    mid = text(a)
    joinroute.sweep(time.time())
    assert launched == []
    apprec.update_if(b, ("queued",), state="failed", why="empty")       # 수거기는 콘솔에 말하지 않는다
    joinroute.sweep(time.time())
    joinroute.sweep(time.time())
    assert launched == [mid]


def test_the_tick_hands_over_a_meeting_whose_group_is_gone(web, launched, monkeypatch):
    monkeypatch.setattr(config, "cli_token", lambda: (TOKEN, web.console.base))
    a, b = send("팀회의1"), send("팀회의2")
    gid = apprec.group([a, b])
    mid = text(a)
    apprec.ungroup(gid)                                 # 하나로 받기를 무르다 끊겼다
    joinroute.sweep(time.time())
    joinroute.sweep(time.time())
    assert launched == [mid]


def test_the_tick_survives_a_console_that_is_down(monkeypatch, capsys):
    monkeypatch.setattr(config, "cli_token", lambda: (TOKEN, "http://127.0.0.1:1"))
    monkeypatch.setattr(config, "cli_request", lambda *a, **k: (_ for _ in ()).throw(ConnectionRefusedError()))
    a, b = send("팀회의1"), send("팀회의2")
    apprec.group([a, b])
    text(a)
    apprec.update_if(b, ("queued",), state="failed", why="repeat")
    joinroute.sweep(time.time())
    assert "ConnectionRefusedError" in capsys.readouterr().err


def test_settle_answers_json(web):
    code, _loc, got = web("/meetings/join/settle", g="nope")
    assert code == 200 and json.loads(got) == {"ok": True, "mid": ""}
    for bad in ("../x", "20990101-000000"):
        assert web("/meetings/join/settle", m=bad)[0] == 200


def test_the_tick_measures_what_the_console_missed(sent):
    send("팀회의1")
    rid = send("팀회의2", measure=False)
    joinroute.sweep(time.time())
    assert "secs" not in apprec.load(rid)               # 콘솔이 재는 중일 수 있다
    rec = apprec.load(rid)
    apprec._save(rec, time.time() - 120)
    joinroute.sweep(time.time())
    assert apprec.load(rid)["secs"] == 2100.0 and len(sent) == 1


@pytest.mark.parametrize("call, title", [
    (lambda: joinroute.post_undo("x", {}), "되돌리지 않았다"),
    (lambda: joinroute.post_redo("x", {}), "다시 합치지 않았다"),
    (lambda: joinroute.post_now("x", {}), "정리하지 않았다"),
    (lambda: joinroute.post_apart({}), "따로 두지 않았다"),
    (lambda: joinroute.post_rec({"r": ["y"]}), "하나로 받지 않았다"),
    (lambda: joinroute.post_rec({"r": ["y"], "off": ["1"]}), "하나로 받기를 되돌리지 않았다"),
])
def test_a_refusal_is_titled_by_what_was_pressed(monkeypatch, call, title):
    """「합치기를 하지 않았다」는 합치기를 누른 때의 말이다 — 되돌리기가 거절되면 되돌리지 않았다고 말한다."""
    def no(*a, **k):
        raise join.Refused(409, "회신 초안을 쓰는 중이다")

    def no_rec(*a, **k):
        raise apprec.Refused(409, "gone", "없는 녹음이다")
    for name in ("undo", "redo", "settle"):
        monkeypatch.setattr(join, name, no)
    monkeypatch.setattr(join, "group_of", lambda mid: ("g", []))
    monkeypatch.setattr(join, "receive", no_rec)
    monkeypatch.setattr(join, "release", no_rec)
    monkeypatch.setattr(apprec, "load", lambda rid: {})
    monkeypatch.setattr(apprec, "open_group", lambda rec: "g")
    code, page, _ = call()
    assert code in (400, 409) and f"</span> {title}</b>" in page and "합치기를 하지 않았다" not in page
