"""고를 할 일의 라우트, 정리 완료 알림, 거두기, 목록 상태, `meeting-done`(이슈 #20788)."""
import importlib.machinery
import importlib.util
import io
import contextlib
import json
import os
import re
import sqlite3
import sys
import urllib.error
from unittest import mock

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))

import config
import console
import defaults
import meetings
import join
import notifshape
import notify
import pickroute
import picks
import tracker
from helpers import LiveConsole

TOKEN = "pickroute-token"
SUBJECT = "가온물산 단말 교체 일정 통화"
RAW = "02:30\n시험 단말 두 대 다 입고 화면이 늦게 떠요.\n"
# 시안(`specs/2026-12-29-meeting-picks-20788-mockups/src/data.js`)의 지어낸 여섯 건 — 내 몫 2, 담당 미정 2, 남의 몫 2
MINE = ["- [ ] (한도윤) 입고 화면이 늦게 뜨는 까닭을 알려 준다 [⏱ 02:41]",
        "- [ ] (한도윤 프로·문태오 PO) 반품 화면 검수 기준 초안을 보낸다 [⏱ 06:18]"]
UNSURE = ["- [ ] 창고 와이파이 음영 구역을 다시 잰다 [⏱ 09:05]",
          "- [ ] (익명 화자 1) 예비 단말 수령 날짜를 정한다 [⏱ 11:32]"]
OTHERS = ["- [ ] (배 과장) 작업자 명단과 교대표를 보내 준다 [⏱ 12:10]",
          "- [ ] (서지안 프로) 교육 자료의 그림을 새 판으로 바꾼다 [⏱ 14:47]"]
SIX = MINE + UNSURE + OTHERS


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "MEETINGS_DIR", str(tmp_path / "m"))
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(config, "ME_NAME", "한도윤")
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def sent(monkeypatch):
    got = []
    monkeypatch.setattr(notify, "emit_detail", lambda kind, title, **kw: got.append(dict(kw, kind=kind, title=title)) or (True, ""))
    return got


def _notes(mid, lines):
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write("# 회의\n\n## 액션 아이템\n\n" + "\n".join(lines) + "\n")


def _mk(lines=SIX, status="완료", run="run-1", anon=0):
    os.makedirs(meetings.MEETINGS_DIR, exist_ok=True)
    mid = meetings.create_meeting(RAW, "통화 녹음", "paste")
    meta = meetings.load_meta(mid)
    meta.update(status=status, subject=SUBJECT, run={"label": run})
    meetings._write_meta(mid, meta)
    _notes(mid, lines)
    if anon:
        with open(os.path.join(meetings.MEETINGS_DIR, mid, "speakers.json"), "w", encoding="utf-8") as f:
            json.dump({"status": "ok", "clusters": [{"name": None, "turns": []} for _ in range(anon)]}, f)
    return mid


def _tidied(mid):
    code, body = pickroute.tidied(mid, {})
    assert code == 200, body
    return body["told"]


def _no_item_text(note):
    for line in SIX:
        text = re.sub(r"^- \[ \] (\([^)]*\) )?|\s*\[⏱.*$", "", line)
        assert text not in note["title"] + note.get("body", ""), text


# ── 알림 ───────────────────────────────────────────────────────────────

def test_mine_asks_with_the_rest_counted(sent):
    mid = _mk()
    assert _tidied(mid) is True
    note, = sent
    since = picks.load(mid)["since"]
    assert (note["kind"], note["lane"], note["title"], note["about"]) == \
        ("report_ask", "ask", f"내 몫 2건 — {SUBJECT}", f"내 몫 2건 — {SUBJECT}")
    assert note["url"] == f"{config.OPS_SVC_BASE}/meetings/{mid}#pick"
    assert note["body"] == "담당 미정 2 · 남의 몫 2. 눌러서 하나씩 고른다"
    assert since and note["dedup"] == f"meetpick:{mid}:{since}"
    _no_item_text(note)


def test_unsure_only_is_a_quiet_result(sent):
    mid = _mk(UNSURE + OTHERS)
    _tidied(mid)
    note, = sent
    assert (note["kind"], note["lane"], note["title"]) == ("other", "result", f"담당 미정 2건 — {SUBJECT}")
    assert note["body"] == "남의 몫 2. 내 것이 있는지 본다"
    assert note["url"].endswith(f"/meetings/{mid}#pick")


def test_no_name_counts_every_item(sent, monkeypatch):
    monkeypatch.setattr(config, "ME_NAME", "")
    mid = _mk()
    _tidied(mid)
    note, = sent
    assert (note["lane"], note["title"], note["body"]) == ("result", f"할 일 6건 — {SUBJECT}", "눌러서 나를 고르면 내 몫이 먼저 선다")
    assert note["url"].endswith("#pick")


@pytest.mark.parametrize("lines", [OTHERS, []])
def test_nothing_to_pick_keeps_todays_form(sent, lines):
    mid = _mk(lines)
    _tidied(mid)
    note, = sent
    assert (note["kind"], note["title"]) == ("other", f"회의록 정리 완료: {SUBJECT}")
    assert not note.get("lane")
    old = notifshape.shape("result", "other", note["title"], "", note["url"])       # `bin/notify` 로 보내던 때의 꼴
    assert notifshape.shape("result", "other", note["title"], "", note["url"], about=note["about"], gist=note["gist"]) == old
    assert note["url"] == f"{config.OPS_SVC_BASE}/meetings/{mid}" and not note.get("body")


def test_zero_counts_are_not_written(sent):
    mid = _mk(MINE)
    _tidied(mid)
    assert sent[0]["body"] == "눌러서 하나씩 고른다"


def test_unnamed_speakers_are_counted(sent):
    _tidied(_mk(anon=2))
    assert sent[0]["body"].endswith("고른다 · 익명 화자 2명")
    _tidied(_mk(OTHERS, anon=2))
    assert sent[1]["title"] == f"회의록 정리 완료: {SUBJECT} · 익명 화자 2명 — 듣고 이름 등록"


@pytest.mark.parametrize("setting, lines, lane", [
    ("", UNSURE, "result"), ("unset", UNSURE, "ask"), ("unset", MINE, "ask"), ("off", SIX, "result")])
def test_pick_ask_setting(sent, conn, setting, lines, lane):
    if setting:
        tracker.setting_set(conn, pickroute.PICK_ASK.key, setting)
        conn.commit()
    _tidied(_mk(lines))
    assert (sent[0]["kind"], sent[0]["lane"]) == (("report_ask", "ask") if lane == "ask" else ("other", "result"))


def test_notice_reads_as_the_meeting(sent):
    """잠금 화면에 서는 꼴 — 머리 말은 핵심이 붙이고 갈 곳은 「회의록」이다."""
    mid = _mk()
    _tidied(mid)
    note = sent[0]
    title, body = notifshape.shape(note["lane"], note["kind"], note["title"], note["body"], note["url"], about=note["about"])
    assert title == f"답 필요 · 내 몫 2건 — {SUBJECT}"
    assert body == "담당 미정 2 · 남의 몫 2. 눌러서 하나씩 고른다\n→ 회의록"


def test_one_notice_per_run(sent, conn):
    mid = _mk()
    assert _tidied(mid) is True and _tidied(mid) is False
    assert len(sent) == 1
    first = picks.board(mid, conn)["items"][0]
    picks.apply(mid, conn, [{"key": first["k"], "act": "drop", "rev": 0}])
    meta = meetings.load_meta(mid)
    meta["run"] = {"label": "run-2"}
    meetings._write_meta(mid, meta)
    assert _tidied(mid) is True and _tidied(mid) is False
    assert [n["title"] for n in sent] == [f"내 몫 2건 — {SUBJECT}", f"내 몫 1건 — {SUBJECT}"]
    assert picks.load(mid)["told"] == "run-2"
    assert all(n["burst"] is False for n in sent)       # 바로 재정리한 것이 앞 알림에 묻히지 않는다


def test_failed_notice_is_not_repeated(sent, monkeypatch):
    """기록한 뒤 알림을 못 지으면 503 이다 — `meeting-done` 이 옛 제목으로 대신 보내므로 다시 불러도 또 알리지 않는다."""
    mid = _mk()

    def boom(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    with monkeypatch.context() as m:
        m.setattr(picks, "tally", boom)
        assert pickroute.tidied(mid, {})[0] == 503
    assert _tidied(mid) is False and sent == []


def test_broken_record_keeps_the_old_list_state(sent):
    good, bad = _mk(), _mk()
    for mid in (good, bad):
        _tidied(mid)
    with open(os.path.join(meetings.MEETINGS_DIR, bad, "picks.json"), "w") as f:
        f.write("{깨짐")
    assert set(pickroute.states([dict(meetings.load_meta(m), id=m) for m in (good, bad)])) == {good}


def test_reviewed_meeting_gets_the_plain_form(sent):
    mid = _mk()
    meetings.handle_reviewed(mid, {})
    _tidied(mid)
    assert sent[0]["title"] == f"회의록 정리 완료: {SUBJECT}" and "#pick" not in sent[0]["url"]


def test_tidied_refuses(sent):
    assert pickroute.tidied("20260101-000000", {})[0] == 404
    code, body = pickroute.tidied(_mk(status="처리중"), {})
    assert code == 409 and body["ok"] is False and body["why"]
    mid = _mk()
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "picks.json"), "w") as f:
        f.write("{깨짐")
    code, body = pickroute.tidied(mid, {})
    assert code == 503 and body["why"] and not sent


# ── 거두기 ─────────────────────────────────────────────────────────────

def _settled(mid):
    return pickroute.settled({"dedup": f"meetpick:{mid}:2026-12-29T15:02:11"}, "2026-12-29T16:00:00")


def _choose(conn, mid, *acts):
    items = picks.board(mid, conn)["items"]
    picks.apply(mid, conn, [{"key": it["k"], "act": a, "rev": it["rev"]} for it, a in zip(items, acts)])


def test_settled(conn):
    mid = _mk(MINE + OTHERS)
    assert _settled(mid) is False
    _choose(conn, mid, "drop", "reply")
    assert _settled(mid) is False                                   # 담고 안 쓴 초안
    rec = picks.load(mid)
    rec["replies"] = [{"n": 1, "state": "done"}]
    next(p for p in rec["picks"] if p["act"] == "reply")["reply"] = 1
    picks.save(mid, rec)
    assert _settled(mid) is True


def test_settled_by_review_or_delete(conn):
    mid = _mk()
    meetings.handle_reviewed(mid, {})
    assert _settled(mid) is True
    meetings.handle_delete(mid)
    assert _settled(mid) is True


def test_unreadable_is_not_settled(conn):
    mid = _mk(OTHERS)
    assert _settled(mid) is True                                    # 고를 것이 없다
    os.unlink(os.path.join(meetings.MEETINGS_DIR, mid, "notes.md"))
    assert _settled(mid) is False
    _notes(mid, OTHERS)
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "picks.json"), "w") as f:
        f.write("{깨짐")
    assert _settled(mid) is False
    assert pickroute.settled({"dedup": "meetpick:"}, "") is False


def test_resolver_is_registered():
    """5분 tick 프로세스도 이 등록으로 싣는다 — 콘솔 없이 도는 자리다."""
    spec = importlib.util.spec_from_file_location("wdplugin_meetings_p", os.path.join(_PLUGIN, "plugin.py"))
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    reg = mock.MagicMock()
    plugin.register(reg)
    reg.notify_resolver.assert_called_once_with("meetpick:", pickroute.settled)


# ── 합쳐진 회의록(이슈 #20811) ─────────────────────────────────────────

@pytest.fixture
def two(monkeypatch):
    monkeypatch.setattr(meetings, "launch", lambda mid: None)
    return [_mk(status="완료"), _mk(status="완료")]


def test_a_part_that_finishes_tidying_after_joining_says_nothing(two, sent):
    late = two[0]
    meta = meetings.load_meta(late)
    meetings._write_meta(late, {**meta, "status": "처리중"})          # 정리가 끝나기 전에 합쳤다
    mid = join.make(two)
    assert pickroute.tidied(late, {}) == (200, {"ok": True, "told": False}) and sent == []
    join.undo(mid)
    assert pickroute.tidied(mid, {}) == (200, {"ok": True, "told": False}) and sent == []


def test_the_ask_of_a_joined_part_is_taken_back(two):
    assert _settled(two[0]) is False
    join.make(two)
    assert _settled(two[0]) is True


def test_every_action_but_tidied_is_shut_on_a_joined_part_and_an_undone_one(two):
    mid = join.make(two)
    with LiveConsole() as lc:
        def shut(target, why):
            for tail in ("/picks", "/me", "/fielded", "/reply"):
                st, out = _post(lc, f"/meetings/{target}{tail}", {"picks": "[]", "name": "a", "issue": "1", "keys": "a", "n": "1"})
                assert st == 409 and out["ok"] is False and why in out["why"], tail
            for tail in ("/rerun", "/speakers/name", "/terms/add", "/to-issues", "/reviewed", "/share"):
                st, _loc, body = lc.post(f"/meetings/{target}{tail}", {}, token=TOKEN)
                assert st == 409 and why in body, tail
            assert _post(lc, f"/meetings/{target}/tidied", {})[1] == {"ok": True, "told": False}
            # 회신 세션의 끝 보고도 받는다 — 막으면 되돌리는 사이에 쓰던 초안이 사라지고 5분 일이 영영 다시 부른다
            st, out = _post(lc, f"/meetings/{target}/replied", {"n": "1"})
            assert st == 404 and "없는 회신 초안" in out["why"]
        shut(two[0], "합친 회의록에서 한다")
        assert lc.post(f"/meetings/{two[0]}/delete", {}, token=TOKEN)[0] == 409
        join.undo(mid)
        shut(mid, "되돌린")
        assert lc.post(f"/meetings/{mid}/delete", {}, token=TOKEN)[0] == 302
        assert meetings.load_meta(mid) is None and meetings.load_meta(two[0]) is not None


def test_the_write_checks_again_inside_the_lock(two, sent):
    """화면의 문(`plugin._action`)을 지난 뒤에 합쳐질 수 있다 — 쓰는 자리가 잠금 안에서 다시 잰다."""
    join.make(two)
    for code, out in (pickroute.apply(two[0], {"picks": ["[]"]}),
                      pickroute.fielded(two[0], {"issue": ["1"], "keys": ["a"]}),
                      pickroute.draft(two[0], {})):
        assert code == 409 and "합친 회의록에서 한다" in out["why"]


def test_tidied_reads_the_status_inside_the_lock(monkeypatch, sent):
    mid = _mk()
    real = picks.locked

    @contextlib.contextmanager
    def rerun_first(target):
        with real(target):
            meetings._write_meta(target, {**meetings.load_meta(target), "status": "처리중"})
            yield
    monkeypatch.setattr(picks, "locked", rerun_first)
    assert pickroute.tidied(mid, {})[0] == 409 and sent == []


# ── 「나는 누구인가」 ────────────────────────────────────────────────────

def test_me_takes_a_name_from_the_board(monkeypatch, conn):
    monkeypatch.setattr(config, "ME_NAME", "")
    mid = _mk()
    assert pickroute.me(mid, {"name": ["홍길동"]})[0] == 400
    code, body = pickroute.me(mid, {"name": ["서지안 프로"]})
    assert code == 200 and body["board"]["named"] is True and body["board"]["me"] == "서지안"
    assert defaults.resolve_spec(conn, picks.ME).value == "서지안"
    assert pickroute.me(mid, {"name": ["배 과장"]})[0] == 409
    assert "meetings.me" in defaults.LOCAL_ONLY


# ── 라우트 ─────────────────────────────────────────────────────────────

def _post(lc, path, form, token=TOKEN):
    st, _loc, body = lc.post(path, form, token=token)
    return st, json.loads(body)


def test_picks_routes(conn):
    mid = _mk()
    base = f"/meetings/{mid}"
    with LiveConsole() as lc:
        st, body = lc.get(base + "/picks")
        board = json.loads(body)
        assert st == 200 and board["mid"] == mid and len(board["items"]) == 6
        first = board["items"][0]
        st, out = _post(lc, base + "/picks", {"picks": json.dumps([{"key": first["k"], "act": "drop", "rev": 0}])})
        assert st == 200 and out["ok"] and out["raced"] == [] and out["board"]["items"][0]["act"] == "drop"
        for bad in ("", "{", "{}", "5", '[{"key": 1}]'):
            st, out = _post(lc, base + "/picks", {"picks": bad})
            assert st == 400 and out["ok"] is False and out["why"], bad
        st, out = _post(lc, base + "/fielded", {"issue": "77", "keys": f'{board["items"][1]["k"]},{first["k"]}'})
        assert st == 200 and out == {"ok": True, "marked": [board["items"][1]["k"]], "skipped": [first["k"]]}
        for form in ({"issue": "x", "keys": "a"}, {"issue": "7"}, {"keys": "a"}):
            assert _post(lc, base + "/fielded", form)[0] == 400
        for tail in ("/picks", "/me", "/tidied", "/fielded"):
            st, out = _post(lc, "/meetings/20260101-000000" + tail, {"picks": "[]", "name": "a", "issue": "1", "keys": "a"})
            assert st == 404 and out["ok"] is False, tail
            assert lc.post(base + tail, {})[0] == 403
        assert lc.get("/meetings/20260101-000000/picks")[0] == 404
        with open(os.path.join(meetings.MEETINGS_DIR, mid, "picks.json"), "w") as f:
            f.write("{깨짐")
        assert lc.get(base + "/picks")[0] == 503
        st, out = _post(lc, base + "/picks", {"picks": "[]"})
        assert st == 503 and out["why"]


def test_tracker_failure_is_503(monkeypatch):
    mid = _mk()

    def boom(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "connect", boom)
    assert pickroute.apply(mid, {"picks": ["[]"]})[0] == 503
    assert pickroute.board(mid)[0] == 503


# ── 목록과 상세 머리 ────────────────────────────────────────────────────

def _row(mid):
    page = re.sub(r"(?s)<script.*?</script>", "", meetings.render_list_page("t"))      # 마지막 행이 뒤의 스크립트 글자를 싣지 않게
    return next(r for r in page.split('<div class="rp-2 mt-row"')[1:] if re.search(f'/meetings/{mid}["#/]', r))


def test_list_states(conn):
    mid = _mk()
    assert "확인 필요" in _row(mid)                                  # 옛 회의록은 지금 그대로
    picks.opened(mid)
    assert "고를 것 4" in _row(mid) and f'/meetings/{mid}#pick"' in _row(mid)
    assert 'data-swipe-l="set"' in _row(mid)
    _choose(conn, mid, "issue")
    assert "고를 것 3" in _row(mid) and "이슈로 확인" not in _row(mid)
    _choose(conn, mid, "issue", "reply", "drop", "todo")
    row = _row(mid)
    assert "회신 초안 쓸 것 1" in row and f'/meetings/{mid}#reply"' in row and 'data-swipe-l="set"' in row
    page = meetings.render_detail_page(mid, "t")[1]     # 상세는 고르는 칸이 말한다 — 머리는 되풀이하지 않는다
    assert "회신 초안 쓸 것" not in re.search(r'<header class="card mt-head">.*?</header>', page, re.S).group(0)
    assert '"act": "reply"' in page and 'id="reply"' in page
    rec = picks.load(mid)
    rec["replies"] = [{"n": 1, "state": "done"}]
    next(p for p in rec["picks"] if p["act"] == "reply")["reply"] = 1
    picks.save(mid, rec)
    row = _row(mid)
    assert "할 일 고름" in row and "#pick" not in row and "#reply" not in row


def test_picked_sorts_with_the_confirmed(conn):
    done = _mk(MINE)
    picks.opened(done)
    _choose(conn, done, "drop", "drop")
    waiting = _mk(OTHERS)                                           # 남의 몫뿐 — 확인 필요 그대로
    picks.opened(waiting)
    page = meetings.render_list_page("t")
    assert "할 일 고름" in _row(done) and "확인 필요" in _row(waiting)
    assert page.index(f'/meetings/{waiting}"') < page.index(f'/meetings/{done}"')


def test_reviewed_meeting_is_confirmed(conn):
    mid = _mk()
    picks.opened(mid)
    meetings.handle_reviewed(mid, {})
    assert "확인함" in _row(mid) and "고를 것" not in _row(mid)


def test_issue_only_others_stays_unconfirmed(conn):
    mid = _mk(OTHERS)
    picks.opened(mid)
    _choose(conn, mid, "issue")
    assert "확인 필요" in _row(mid) and "이슈로 확인" not in _row(mid)


# ── 끝 명령 ────────────────────────────────────────────────────────────

def _done_mod():
    path = os.path.join(_PLUGIN, "bin", "meeting-done")
    loader = importlib.machinery.SourceFileLoader("meeting_done", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("meeting_done", loader))
    loader.exec_module(mod)
    return mod


@pytest.fixture
def done(monkeypatch):
    mod, calls = _done_mod(), []
    monkeypatch.setattr(mod.subprocess, "run", lambda args, **kw: calls.append(args))
    return mod, calls


def test_done_tells_the_console(done, sent, monkeypatch):
    mod, calls = done
    mid = _mk()
    with LiveConsole() as lc:
        monkeypatch.setattr(config, "cli_token", lambda: (TOKEN, lc.base))
        assert mod.main(["meeting-done", mid]) == 0
    assert calls == [] and [n["kind"] for n in sent] == ["report_ask"]


def _fails_with(exc):
    def boom(*a, **kw):
        raise exc
    return boom


@pytest.mark.parametrize("exc, falls_back", [
    (urllib.error.URLError("refused"), True),
    (urllib.error.HTTPError("u", 409, "x", {}, io.BytesIO(b'{"why": "x"}')), True),
    (urllib.error.HTTPError("u", 503, "x", {}, io.BytesIO(b"")), True),
    (TimeoutError("timed out"), False),
    (ConnectionResetError("reset"), False)])
def test_done_fallback(done, monkeypatch, exc, falls_back):
    mod, calls = done
    mid = _mk()
    monkeypatch.setattr(config, "cli_token", lambda: (TOKEN, "http://127.0.0.1:1"))
    monkeypatch.setattr(config, "cli_request", _fails_with(exc))
    assert mod.main(["meeting-done", mid]) == 0
    if not falls_back:
        assert calls == []
        return
    (args,) = calls
    assert args[1].endswith("/notify")
    assert args[2:] == ["회의록 정리 완료: 통화 녹음", "--url", f"{config.OPS_SVC_BASE}/meetings/{mid}"]


def test_done_never_fails(done, monkeypatch):
    mod, calls = done
    monkeypatch.setattr(config, "cli_token", lambda: ("", ""))
    assert mod.main(["meeting-done", "20260101-000000"]) == 0      # 토큰이 없으면 대신 보낸다
    assert len(calls) == 1
    assert mod.main(["meeting-done"]) == 0 and mod.main(["meeting-done", "../x"]) == 0
    assert len(calls) == 1
    monkeypatch.setattr(mod.subprocess, "run", _fails_with(OSError("없다")))
    assert mod.main(["meeting-done", "20260101-000000"]) == 0


# ── 발사문과 허용 규칙 ───────────────────────────────────────────────────

def test_launch_hands_the_notice_to_meeting_done(monkeypatch, capsys):
    mid = _mk(status="처리중")
    calls = []
    monkeypatch.setattr(meetings.dispatch, "run_claude",
                        lambda prompt, seq, **kw: calls.append((prompt, kw["allow"])) or ("s", 0, ""))
    meetings.launch(mid)
    prompt, allow = calls[0]
    cmd = os.path.join(config.CLI_ROOT, "plugins", "meetings", "bin", "meeting-done")
    assert f"3. Run: {cmd} {mid}" in prompt
    assert "bin/notify" not in prompt and "익명 화자 N명" not in prompt
    assert f"Bash({cmd} {mid}:*)" in allow
    assert not [r for r in allow if "notify" in r]
    assert "허용 규칙에 넣지 않는다" not in capsys.readouterr().err
