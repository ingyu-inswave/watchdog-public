"""회신 초안 — 세션이 쓰고 콘솔이 임시보관함에 넣는다(이슈 #20788, 설계 3.5)."""
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import threading
import time
import urllib.error
from unittest import mock

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))

import config
import console
import meetings
import notify
import pickroute
import picks
import plugin_registry
import recdoor
import reply
import tracker
from helpers import LiveConsole

TOKEN = "reply-token"
SUBJECT = "가온물산 단말 교체 일정 통화"
RAW = "02:30\n시험 단말 두 대 다 입고 화면이 늦게 떠요.\n"
SIX = ["- [ ] (한도윤) 입고 화면이 늦게 뜨는 까닭을 알려 준다 [⏱ 02:41]",
       "- [ ] (한도윤 프로·문태오 PO) 반품 화면 검수 기준 초안을 보낸다 [⏱ 06:18]",
       "- [ ] 창고 와이파이 음영 구역을 다시 잰다 [⏱ 09:05]",
       "- [ ] (익명 화자 1) 예비 단말 수령 날짜를 정한다 [⏱ 11:32]"]
DRAFT = "# 제목: 입고 화면 지연 회신\n\n안녕하세요.\n확인해서 알려 드리겠습니다.\n"
URL = "https://mail.google.com/mail/u/0/#drafts"


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "MEETINGS_DIR", str(tmp_path / "m"))
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(config, "ME_NAME", "한도윤")
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.delitem(plugin_registry.PROVIDERS, "mail_draft", raising=False)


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


@pytest.fixture
def launched(monkeypatch):
    calls = []
    monkeypatch.setattr(meetings.dispatch, "run_claude",
                        lambda prompt, seq, **kw: calls.append(dict(kw, prompt=prompt)) or (f"subexec-{len(calls)}-r", 0, ""))
    return calls


@pytest.fixture
def labels(monkeypatch):
    """살아 있는 세션 이름 — `box["v"]` 를 바꾼다(None 은 「모른다」)."""
    box = {"v": {"subexec-1-r", "subexec-2-r"}, "reads": 0}

    def read():
        box["reads"] += 1
        return box["v"]

    monkeypatch.setattr(meetings, "_live_run_labels", read)
    return box


class Box:
    def __init__(self, url=URL, err="", there=True, wait=0):
        self.url, self.err, self.there, self.wait, self.saved = url, err, there, wait, []

    def available(self):
        return self.there

    def save(self, subject, body):
        self.saved.append((subject, body))
        time.sleep(self.wait)
        if self.err:
            raise RuntimeError(self.err)
        return self.url


def _provide(monkeypatch, **kw):
    box = Box(**kw)
    monkeypatch.setitem(plugin_registry.PROVIDERS, "mail_draft", box)
    return box


def _mk(lines=SIX):
    os.makedirs(meetings.MEETINGS_DIR, exist_ok=True)
    mid = meetings.create_meeting(RAW, "통화 녹음", "paste")
    meta = meetings.load_meta(mid)
    meta.update(status="완료", subject=SUBJECT)
    meetings._write_meta(mid, meta)
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write("# 회의\n\n## 액션 아이템\n\n" + "\n".join(lines) + "\n")
    return mid


def _pick(mid, conn, *idx, act="reply"):
    items = picks.board(mid, conn)["items"]
    picks.apply(mid, conn, [{"key": items[i]["k"], "act": act, "rev": items[i]["rev"]} for i in idx])


def _write(mid, n=1, text=DRAFT):
    with open(os.path.join(meetings.MEETINGS_DIR, mid, f"reply-{n}.md"), "w", encoding="utf-8") as f:
        f.write(text)


def _last(mid):
    return picks.load(mid)["replies"][-1]


def _age(mid, seconds, **extra):
    rec = picks.load(mid)
    rec["replies"][-1].update(at=int(time.time()) - seconds, **extra)
    picks.save(mid, rec)


def _started(conn, *idx):
    mid = _mk()
    _pick(mid, conn, *(idx or (0, 1)))
    reply.start(mid, conn)
    return mid


# ── 시작 ───────────────────────────────────────────────────────────────

def test_start_writes_the_record_and_launches_once(conn, launched, labels):
    mid = _started(conn)
    r = _last(mid)
    assert (r["n"], r["state"], r["count"], r["label"]) == (1, "run", 2, "subexec-1-r")
    assert [p["reply"] for p in picks.load(mid)["picks"]] == [1, 1]
    assert [i["used"] for i in picks.board(mid, conn)["items"]] == [True, True, False, False]
    assert picks.tally(mid, conn)["reply"] == 0
    (call,) = launched
    assert call["once"] is True and call["model"] == "opus" and call["effort"] is None
    assert "까닭을 알려 준다" in call["prompt"] and "검수 기준 초안" in call["prompt"]
    assert "음영 구역" not in call["prompt"]
    cmd = os.path.join(config.CLI_ROOT, "plugins", "meetings", "bin", "meeting-reply")
    assert f"{cmd} {mid} 1" in call["prompt"] and f"{cmd} {mid} 1 --fail" in call["prompt"]


def test_allow_rules_are_three(conn, launched, labels):
    mid = _started(conn)
    d = os.path.realpath(os.path.join(meetings.MEETINGS_DIR, mid))
    cmd = os.path.join(config.CLI_ROOT, "plugins", "meetings", "bin", "meeting-reply")
    allow = launched[0]["allow"]
    assert len(launched[0]["shut"]) == 1 and f"Read(/{launched[0]['shut'][0]}/**)" in allow     # 그 건의 폴더에만 가둔다(이슈 #20882)
    assert allow == [f"Read(/{d}/**)", f"Edit(/{d}/reply-1.md)", f"Bash({cmd} {mid} 1:*)"]


def test_start_refuses(conn, launched, labels):
    mid = _mk()
    with pytest.raises(reply.Refused) as e:
        reply.start(mid, conn)
    assert e.value.code == 400 and launched == []
    _pick(mid, conn, 0)
    reply.start(mid, conn)
    _pick(mid, conn, 1)
    with pytest.raises(reply.Refused) as e:
        reply.start(mid, conn)
    assert e.value.code == 409 and len(launched) == 1


@pytest.mark.parametrize("res, why", [(("", 1, "자리가 없다"), "자리가 없다"), (OSError("claude 가 없다"), "claude 가 없다")])
def test_failed_launch(conn, labels, monkeypatch, res, why):
    def run(*a, **kw):
        if isinstance(res, Exception):
            raise res
        return res

    monkeypatch.setattr(meetings.dispatch, "run_claude", run)
    mid = _started(conn)
    assert (_last(mid)["state"], _last(mid)["why"]) == ("fail", why)
    assert [i["used"] for i in picks.board(mid, conn)["items"]][:2] == [False, False]
    assert picks.tally(mid, conn)["reply"] == 2


def test_next_draft_takes_only_the_unused(conn, launched, labels, sent):
    mid = _started(conn, 0)
    _write(mid)
    reply.finish(mid, 1)
    _pick(mid, conn, 2)
    reply.start(mid, conn)
    assert (_last(mid)["n"], _last(mid)["count"]) == (2, 1)
    assert launched[1]["allow"][1].endswith("reply-2.md)")


# ── 결과 받기 ──────────────────────────────────────────────────────────

def test_done(conn, launched, labels, sent, monkeypatch):
    box, mid = _provide(monkeypatch), _started(conn)
    _write(mid)
    reply.finish(mid, 1)
    assert box.saved == [("입고 화면 지연 회신", "안녕하세요.\n확인해서 알려 드리겠습니다.")]
    assert picks.board(mid, conn)["draft"] == {
        "n": 1, "state": "done", "why": "", "subject": "입고 화면 지연 회신", "text": "안녕하세요.\n확인해서 알려 드리겠습니다.",
        "url": URL, "nomail": False, "count": 2}
    (note,) = sent
    assert (note["lane"], note["title"], note["url"]) == \
        ("result", f"회신 초안 — {SUBJECT}", f"{config.OPS_SVC_BASE}/meetings/{mid}#reply")
    assert "입고 화면" not in note["body"]


def test_foreign_url_is_dropped(conn, launched, labels, sent, monkeypatch):
    _provide(monkeypatch, url="https://example.com/x")
    mid = _started(conn)
    _write(mid)
    reply.finish(mid, 1)
    assert (_last(mid)["state"], _last(mid)["url"]) == ("done", "")


@pytest.mark.parametrize("provider, why, nomail", [
    (None, "", True), ({"there": False}, "", True), ({"err": "저장 실패: APPEND"}, "저장 실패: APPEND", False)])
def test_kept(conn, launched, labels, sent, monkeypatch, provider, why, nomail):
    if provider is not None:
        _provide(monkeypatch, **provider)
    mid = _started(conn)
    _write(mid)
    reply.finish(mid, 1)
    d = picks.board(mid, conn)["draft"]
    assert (d["state"], d["why"], d["nomail"], d["url"]) == ("kept", why, nomail, "") and d["text"]
    (note,) = sent
    assert (note["lane"], note["title"]) == ("result", f"회신 글 — {SUBJECT}")
    assert [i["used"] for i in picks.board(mid, conn)["items"]][:2] == [True, True]


@pytest.mark.parametrize("text, why_in, why", [
    (None, "", "회신 글 파일이 없다"), ("제목만\n\n  \n", "", "본문이 비었다"), (DRAFT, "원문이\n비었다", "원문이 비었다")])
def test_fail(conn, launched, labels, sent, monkeypatch, text, why_in, why):
    box, mid = _provide(monkeypatch), _started(conn)
    if text is not None:
        _write(mid, text=text)
    reply.finish(mid, 1, why_in)
    assert _last(mid)["state"] == "fail" and why in _last(mid)["why"] and box.saved == []
    (note,) = sent
    assert (note["lane"], note["title"], note["url"].endswith(f"/meetings/{mid}#reply")) == \
        ("alert", f"회신 글을 못 썼다 — {SUBJECT}", True)
    assert why not in note.get("body", "")
    assert picks.tally(mid, conn)["reply"] == 2


def test_finish_twice_makes_one_draft(conn, launched, labels, sent, monkeypatch):
    box, mid = _provide(monkeypatch, wait=0.2), _started(conn)
    _write(mid)
    threads = [threading.Thread(target=reply.finish, args=(mid, 1)) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    reply.finish(mid, 1)
    reply.finish(mid, 1, "늦게 온 실패")
    assert len(box.saved) == 1 and len(sent) == 1 and _last(mid)["state"] == "done"


def test_provider_is_called_outside_the_lock(conn, launched, labels, sent, monkeypatch):
    mid = _started(conn)
    _write(mid)
    got = []

    class Peek(Box):
        def save(self, subject, body):
            def take():
                with picks.locked(mid):
                    got.append(picks.board(mid, tracker.connect())["draft"]["state"])

            t = threading.Thread(target=take)
            t.start()
            t.join(3)
            return URL

    monkeypatch.setitem(plugin_registry.PROVIDERS, "mail_draft", Peek())
    reply.finish(mid, 1)
    assert got == ["run"]


def test_finish_unknown_number(conn, launched, labels):
    with pytest.raises(reply.Refused) as e:
        reply.finish(_started(conn), 7)
    assert e.value.code == 404


# ── 다시 넣기 ──────────────────────────────────────────────────────────

def test_resave(conn, launched, labels, sent, monkeypatch):
    _provide(monkeypatch, err="망이 끊겼다")
    mid = _started(conn)
    with pytest.raises(reply.Refused) as e:
        reply.resave(mid, 1)
    assert e.value.code == 409
    _write(mid)
    reply.finish(mid, 1)
    box = _provide(monkeypatch)
    reply.resave(mid, 1)
    assert len(box.saved) == 1 and len(launched) == 1 and len(sent) == 1
    assert (_last(mid)["state"], _last(mid)["why"], _last(mid)["url"]) == ("done", "", URL)
    with pytest.raises(reply.Refused) as e:
        reply.resave(mid, 1)
    assert e.value.code == 409 and len(box.saved) == 1


def test_resave_while_saving_is_refused(conn, launched, labels, sent, monkeypatch):
    mid = _started(conn)
    _write(mid)
    reply.finish(mid, 1)
    box = _provide(monkeypatch)
    _age(mid, 0, claim=time.time())
    with pytest.raises(reply.Refused):
        reply.resave(mid, 1)
    assert box.saved == []


# ── 말없이 끝난 세션 ───────────────────────────────────────────────────

@pytest.mark.parametrize("live, age, dead", [
    (set(), 5, False), (set(), 60, True), ({"subexec-1-r"}, 7200, False), (None, 25 * 60, False), (None, 31 * 60, True)])
def test_lost_session(conn, launched, labels, live, age, dead):
    mid = _started(conn)
    labels["v"] = live
    _age(mid, age)
    d = picks.board(mid, conn)["draft"]
    assert d["state"] == ("fail" if dead else "run") and bool(d["why"]) is dead
    assert picks.tally(mid, conn)["reply"] == (2 if dead else 0)
    assert [i["used"] for i in picks.board(mid, conn)["items"]][:2] == [not dead, not dead]
    assert reply.running(mid) is (not dead)
    assert _last(mid)["state"] == "run"        # 보는 것은 적지 않는다


def test_sweep_records_and_tells_once(conn, launched, labels, sent, monkeypatch):
    box, mid = _provide(monkeypatch), _started(conn)
    labels["v"] = set()
    reply.sweep(time.time())
    assert _last(mid)["state"] == "run" and sent == []       # 유예 안
    _age(mid, 60)
    reply.sweep(time.time())
    reply.sweep(time.time())
    assert _last(mid)["state"] == "fail" and _last(mid)["why"]
    (note,) = sent
    assert (note["lane"], note["title"]) == ("alert", f"회신 글을 못 썼다 — {SUBJECT}")
    reply.finish(mid, 1)                                    # 글이 없는 늦은 보고 — 그대로다
    assert _last(mid)["state"] == "fail" and len(sent) == 1
    _write(mid)
    reply.finish(mid, 1)
    assert _last(mid)["state"] == "done" and len(box.saved) == 1


def test_written_but_unreported(conn, launched, labels, sent, monkeypatch):
    """세션이 글을 다 썼는데 끝 보고가 못 닿았다(콘솔이 다시 뜨던 때) — 못 썼다고 하지 않고 다음 쓸기가 콘솔에 넘긴다.
    메일 제공자는 콘솔에만 실려 있어 5분 일이 스스로 넣지 않는다."""
    box, mid = _provide(monkeypatch), _started(conn)
    _write(mid)
    labels["v"] = set()
    _age(mid, 60)
    assert picks.board(mid, conn)["draft"]["state"] == "run" and reply.running(mid)
    monkeypatch.setattr(config, "cli_token", lambda: (TOKEN, "http://127.0.0.1:9"))
    reply.sweep(time.time())            # 콘솔이 아직 꺼져 있다 — 그대로 두고 다음에 다시
    assert _last(mid)["state"] == "run" and not box.saved and not sent
    with LiveConsole() as lc:
        monkeypatch.setattr(config, "cli_token", lambda: (TOKEN, lc.base))
        reply.sweep(time.time())
        reply.sweep(time.time())
    assert _last(mid)["state"] == "done" and len(box.saved) == 1
    assert [n["title"] for n in sent] == [f"회신 초안 — {SUBJECT}"]
    assert sent[0]["burst"] is False    # 못 썼다는 알림 뒤 10분 안이어도 폰에 간다


def test_late_text_holds_the_folder(conn, launched, labels):
    """거둔 초안의 늦은 글을 넣는 동안은 지우거나 새로 쓰지 않는다."""
    mid = _started(conn)
    _age(mid, 60, state="fail", claim=time.time())
    assert reply.running(mid)


def test_sweep_resolves_a_cut_claim(conn, launched, labels, sent, monkeypatch):
    """콘솔이 잡고(`claim`) 넣기 전후에 다시 뜬 것 — 「쓰는 중」에 멈추지 않는다."""
    box, mid = _provide(monkeypatch), _started(conn)
    _write(mid)
    _age(mid, 600, claim=time.time() - 10)
    reply.sweep(time.time())
    assert _last(mid)["state"] == "run" and reply.running(mid)
    _age(mid, 600, claim=time.time() - 3600)
    reply.sweep(time.time())
    r = _last(mid)
    assert r["state"] == "kept" and r["why"] and "claim" not in r
    assert [n["title"] for n in sent] == [f"회신 글 — {SUBJECT}"] and box.saved == []
    reply.resave(mid, 1)
    assert _last(mid)["state"] == "done" and len(box.saved) == 1


def test_sweep_skips_a_broken_record(conn, launched, labels, sent):
    mid, other = _started(conn), _started(conn)
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "picks.json"), "w") as f:
        f.write("{깨짐")
    labels["v"] = set()
    _age(other, 60)
    reply.sweep(time.time())
    assert _last(other)["state"] == "fail" and reply.running(mid) is False


def test_labels_are_read_once_a_page(conn, launched, labels, sent):
    mids = [_started(conn), _started(conn)]
    for mid in mids:
        _age(mid, 60)
        meta = meetings.load_meta(mid)
        picks.opened(mid)
        meetings._write_meta(mid, meta)
    labels["reads"] = 0
    pickroute.states([{**meetings.load_meta(m), "id": m} for m in mids])
    assert labels["reads"] == 1
    for mid in mids:
        _write(mid)
        reply.finish(mid, 1)
    labels["reads"] = 0
    pickroute.states([{**meetings.load_meta(m), "id": m} for m in mids])
    assert labels["reads"] == 0


# ── 폴더 지키기 ────────────────────────────────────────────────────────

def test_delete_and_convert_wait_for_the_draft(conn, launched, labels, sent):
    mid = _started(conn)
    d = os.path.join(meetings.MEETINGS_DIR, mid)
    code, body, loc = meetings.handle_delete(mid)
    assert code == 409 and "회신 초안을 쓰는 중이다" in body and loc is None and os.path.isdir(d)
    with pytest.raises(recdoor.Refused) as e:
        recdoor.convert(f"meetings/{mid}", "memo")
    assert e.value.code == 409 and "회신 초안을 쓰는 중이다" in e.value.message and os.path.isdir(d)
    _write(mid)
    reply.finish(mid, 1)
    assert meetings.handle_delete(mid)[0] == 302 and not os.path.exists(d)


def test_lock_is_held_across_processes():
    """`sweep` 은 5분 일 프로세스에서 돈다 — 콘솔의 쓰기와 겹치면 고른 것이 사라진다."""
    import fcntl
    mid = _mk()
    path = os.path.join(meetings.MEETINGS_DIR, mid, ".picks.lock")

    def free():
        with open(path, "a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return False
        return True

    with picks.locked(mid):
        with picks.locked(mid):
            assert not free()
        assert not free()
    assert free()


# ── 라우트, 끝 명령, 등록 ──────────────────────────────────────────────

def test_routes(conn, launched, labels, sent, monkeypatch):
    mid = _mk()
    code, body = pickroute.draft(mid, {})
    assert code == 400 and body["ok"] is False and body["why"]
    _pick(mid, conn, 0)
    code, body = pickroute.draft(mid, {})
    assert code == 200 and body["ok"] and body["board"]["draft"]["state"] == "run"
    assert pickroute.draft(mid, {})[0] == 409
    assert pickroute.drafted(mid, {"n": ["x"]})[0] == 400
    assert pickroute.drafted(mid, {"n": ["9"]})[0] == 404
    _write(mid)
    code, body = pickroute.drafted(mid, {"n": ["1"]})
    assert (code, body["state"]) == (200, "kept")
    box = _provide(monkeypatch)
    code, body = pickroute.draft(mid, {"save": ["1"]})
    assert code == 200 and body["board"]["draft"]["state"] == "done" and len(box.saved) == 1
    assert pickroute.draft(mid, {"save": ["x"]})[0] == 400


def _cli():
    path = os.path.join(_PLUGIN, "bin", "meeting-reply")
    loader = importlib.machinery.SourceFileLoader("meeting_reply", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("meeting_reply", loader))
    loader.exec_module(mod)
    return mod


def test_cli_reports_through_the_console(conn, launched, labels, sent, monkeypatch, capsys):
    mod, mid = _cli(), _started(conn)
    _write(mid)
    with LiveConsole() as lc:
        monkeypatch.setattr(config, "cli_token", lambda: (TOKEN, lc.base))
        assert mod.main(["meeting-reply", mid, "1"]) == 0
        assert _last(mid)["state"] == "kept"
        assert mod.main(["meeting-reply", mid, "9"]) == 1
    assert "9" in capsys.readouterr().err


def test_cli_fail(conn, launched, labels, sent, monkeypatch):
    mod, mid = _cli(), _started(conn)
    with LiveConsole() as lc:
        monkeypatch.setattr(config, "cli_token", lambda: (TOKEN, lc.base))
        assert mod.main(["meeting-reply", mid, "1", "--fail", "원문이 비었다"]) == 0
    assert (_last(mid)["state"], _last(mid)["why"]) == ("fail", "원문이 비었다")


@pytest.mark.parametrize("exc, word", [
    (urllib.error.URLError("refused"), "refused"),
    (urllib.error.HTTPError("u", 503, "x", {}, io.BytesIO('{"why": "기록이 깨졌다"}'.encode())), "기록이 깨졌다"),
    (urllib.error.HTTPError("u", 502, "x", {}, io.BytesIO(b"")), "502"),
    (TimeoutError("timed out"), "timed out")])
def test_cli_refused(monkeypatch, capsys, exc, word):
    mod = _cli()
    monkeypatch.setattr(config, "cli_token", lambda: (TOKEN, "http://127.0.0.1:1"))
    monkeypatch.setattr(config, "cli_request", mock.Mock(side_effect=exc))
    assert mod.main(["meeting-reply", "20260101-000000", "1"]) == 1
    assert word in capsys.readouterr().err


def test_cli_bad_args(monkeypatch):
    mod = _cli()
    for argv in (["x"], ["x", "../a", "1"], ["x", "20260101-000000", "n"], ["x", "20260101-000000", "1", "--fail"]):
        assert mod.main(argv) == 2


def test_registered():
    spec = importlib.util.spec_from_file_location("meetings_plugin", os.path.join(_PLUGIN, "plugin.py"))
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    reg = mock.MagicMock()
    plugin.register(reg)
    reg.tick.assert_any_call("meeting_reply", reply.sweep)
    keys = [c.args[0].key for c in reg.setting.call_args_list]
    assert "meetings.reply_model" in keys and "meetings.reply_effort" in keys
