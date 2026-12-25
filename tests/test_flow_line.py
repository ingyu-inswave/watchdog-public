"""이슈 행이 무거운 시험 줄의 순번과 까닭을 말한다(이슈 #2669). 줄이 켜지면 `linewords.issue_words` 가 `pcwait` 글을 대신한다.

원장은 `test_linestate` 의 도우미로 임시 DB 에 심고, 행은 `flow.one`(상세 패널 — 목록과 같은 재료)로 받는다."""
import datetime
import re

import pytest

import fieldwin
import flow
import flow_view as fv
import linepump
import linestate
import lineseat
import merge_worker
import pcs
import sessionlist as sl
import tracker
from helpers import new_issue
from test_linepump import LG, NOW, TOWER, _pc
from test_linestate import lead, saved, state, w  # noqa: F401 — `w` 는 픽스처

AT = datetime.datetime.fromtimestamp(NOW)


def off(name, *, local=False):
    """빼 둔 PC — 까닭 글(`text`)까지 있다."""
    p = _pc(name, local=local, takes=False, codes=("off",))
    p["reasons"][0]["text"] = "빼 둠"
    return p


@pytest.fixture(autouse=True)
def quiet_world(monkeypatch):
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    board(monkeypatch)


def board(monkeypatch, pcs_=(TOWER, LG)):
    monkeypatch.setattr(pcs, "current_board", lambda now=None: list(pcs_))


def issue(w, title="줄에 선 것", **kw):
    iid = new_issue(w.conn, title, **kw)
    w.conn.execute("UPDATE issue SET state='doing' WHERE id=?", (iid,))
    w.conn.commit()
    return iid


def row(w, iid):
    return flow.one(w.conn, iid, now=AT)


def began(w, rid, ago):
    """도는 자리를 `ago` 초 전에 시작한 것으로."""
    w.conn.execute("UPDATE pc_run SET started=? WHERE id=?", (pcs._stamp(NOW - ago), rid))
    w.conn.commit()


def session_run(w, iid, ago, pc="lg"):
    rid = pcs.run_begin(w.conn, repo="demo", kind="k", caller="session", label="t", sha="", issue_id=iid, now=NOW)
    pcs.run_update(w.conn, rid, now=NOW, pc=pc, state="running")
    began(w, rid, ago)
    return rid


# ── 판단서 9절 「이슈 행」의 일곱 줄 ─────────────────────────────────────────


def gate(w, iid, monkeypatch):
    rid, _ = lead(w, issue=iid)
    began(w, rid, 9 * 60)
    return "lg 에서 게이트 도는 중 · 9분째", "게이트 9분째", "work"


def session(w, iid, monkeypatch):
    session_run(w, iid, 5 * 60)
    return "lg 에서 시험 도는 중 · 5분째", "시험 5분째", "work"


def starting(w, iid, monkeypatch):
    w.merge(issue=iid)
    w.tick()
    pc = linestate.read(w.conn, now=NOW)["running"][0]["pc"]
    return f"{pc} 에서 시험 시작하는 중", "시험 시작하는 중", "work"


def waiting(w, iid, monkeypatch):
    lead(w, issue=issue(w, "앞"))
    w.merge(issue=iid, came=NOW - 4 * 60)
    return "시험 줄 1번째 · 같은 저장소 앞 요청을 기다림 · 4분째", "시험 1번째 · 4분째", "wait"


def no_pc(w, iid, monkeypatch):
    board(monkeypatch, (off("tower", local=True), off("lg")))
    w.merge(issue=iid, came=NOW - 31 * 60)
    return re.compile(r"시험 줄 1번째 · .+ · 31분째"), "시험 1번째 · 갈 PC 없음", "wait"


def halted(w, iid, monkeypatch):
    rid, _ = w.merge(issue=iid, came=NOW - 31 * 60)
    w.conn.execute("UPDATE pc_run SET beat=? WHERE id=?", (int(NOW) - linestate.HALT_S - 30, rid))
    w.conn.commit()
    return "시험 줄 멈춤 · 31분째", "시험 줄 멈춤 · 31분째", "wait"


def running_and_waiting(w, iid, monkeypatch):
    session_run(w, iid, 5 * 60, pc="tower")
    lead(w, issue=issue(w, "앞"))
    w.merge(issue=iid, came=NOW - 4 * 60)
    return "tower 에서 시험 도는 중 · 5분째 · 하나 더 1번째", "시험 5분째", "work"


@pytest.mark.parametrize("case", [gate, session, starting, waiting, no_pc, halted, running_and_waiting])
def test_the_issue_row_says_the_line(w, monkeypatch, case):
    iid = issue(w)
    text, phone, kind = case(w, iid, monkeypatch)
    r = row(w, iid)
    assert text.fullmatch(r["why"]) if hasattr(text, "fullmatch") else r["why"] == text, r["why"]
    assert (r["lead"], r["pc_wait"]) == (kind, r["why"])
    assert r["line_words"] == {"text": r["why"], "phone": phone, "work": kind == "work", "iid": iid}
    (cell,) = [c for c in fv._cells(r) if c["k"] == "why"]
    assert (re.sub("<[^>]+>", "", cell["vf"]), re.sub("<[^>]+>", "", cell["vm"] or cell["vf"])) == (r["why"], phone)
    assert fieldwin.word(r, None, known=True) == fieldwin.BUSY                 # 줄의 기다림도 일하는 중의 한 꼴


# ── 태운 머지와 끝맺는 묶음 ──────────────────────────────────────────────────


def bundle(w):
    """앞장 #a 가 태운 #b 와 lg 에서 9분째 → `(a, b, 앞 자리, 앞 요청)`."""
    a, b = issue(w, "앞장"), issue(w, "태운 것")
    rid, mr = w.merge(issue=a)
    _, rider = w.merge(issue=b)
    pcs.run_update(w.conn, rid, now=NOW, pc="lg", state="running")
    began(w, rid, 9 * 60)
    for m in (mr, rider):
        state(w, m, "running")
    lineseat.note(w.conn, rid, "묶음 — 큐 " + merge_worker._queue_ids([rider]), now=NOW)
    return a, b, rid, mr


def test_a_rider_is_in_the_running_gate_not_waiting(w):
    _, b, _, _ = bundle(w)
    r = row(w, b)
    assert (r["lead"], r["why"]) == ("work", "lg 에서 게이트 도는 중 · 9분째")


def test_a_finishing_bundle_is_not_a_wait(w):
    _, b, rid, mr = bundle(w)
    state(w, mr, "merged")
    lineseat.end(w.conn, rid, "done", now=NOW, rc=0)
    r = row(w, b)                                     # 요청 b 는 아직 running 이고 자리는 queued 다
    assert (r["lead"], r["why"], r["pc_wait"], r["line_words"]) == ("work", "게이트 도는 중", "", None)


# ── 앞서는 까닭, 꺼진 줄, 못 읽은 줄 ──────────────────────────────────────────


def test_a_person_waiting_comes_first(w):
    iid = issue(w)
    lead(w, issue=issue(w, "앞"))
    w.merge(issue=iid)
    tracker.add_decision(w.conn, iid, title="물음", body="b", options=["가", "나"])
    r = row(w, iid)
    assert (r["lead"], r["why"]) == ("me", "결정 1건 답 기다림") and r["line_words"]["iid"] == iid


def test_line_off_keeps_todays_words_and_reads_no_line(w, monkeypatch):
    tracker.setting_set(w.conn, "line.on", "0")
    monkeypatch.setattr(linestate, "safe", lambda *a, **k: pytest.fail("꺼진 줄은 안 읽는다"))
    iid = issue(w)
    pcs.run_begin(w.conn, repo="demo", kind="k", caller="session", label="t", sha="", issue_id=iid, now=NOW - 180)
    w.conn.execute("UPDATE pc_run SET pc='lg', beat=?", (int(NOW),))
    w.conn.commit()
    r = row(w, iid)
    assert (r["lead"], r["why"], r["line_words"]) == ("wait", "lg 자리 기다림 · 3분", None)
    assert "/merge#line" not in fv.value_table(r)


def test_an_unread_line_falls_to_the_next_reason(w, monkeypatch):
    iid = issue(w)
    _, mr = w.merge(issue=iid)
    monkeypatch.setattr(linestate, "safe", lambda *a, **k: None)
    r = row(w, iid)
    assert (r["why"], r["pc_wait"], r["line_words"]) == (f"머지 차례 · 큐 {mr}", "", None)


# ── 행의 링크와 「지금」 줄 ───────────────────────────────────────────────────


def test_only_the_now_line_links_to_the_line(w, monkeypatch):
    iid = issue(w)
    lead(w, issue=issue(w, "앞"))
    w.merge(issue=iid, came=NOW - 4 * 60)
    r = row(w, iid)
    table = fv.value_table(r)
    now = re.search(r'<div data-vt="now"><dt>지금</dt><dd>(.*?)</dd></div>', table, re.S).group(1)
    assert now.endswith(f' · <a href="/merge#line-{iid}">줄에서 보기</a>'), now
    assert re.sub("<[^>]+>", "", now).endswith("시험 줄 1번째 · 같은 저장소 앞 요청을 기다림 · 4분째 · 줄에서 보기")
    assert table.count("/merge#line-") == 1
    # 보이는 행(숨은 시트 재료 앞)의 링크 수는 그대로다. 시트 재료의 「지금」 줄에만 하나 는다
    seen = lambda h: (h[:h.index('<div class="rp-acts" hidden>')], h.count("<a "))
    with_line, without = seen(fv.row_html(r, token="T")), seen(fv.row_html(dict(r, line_words=None), token="T"))
    assert with_line[0].count("<a ") == without[0].count("<a ") and with_line[1] == without[1] + 1
    assert "/merge#line-" not in "".join(c["vf"] + (c["vm"] or "") for c in fv._cells(r))


def chain(w):
    """한 행이 말하는 두 이슈 `(닫힌 앞의 것, 열린 뒤의 것)` — 처음 이슈는 닫히면 제 행으로 떨어지고(이슈 #20657) 열린 것끼리는 행이 갈려,
    사슬의 둘째와 셋째를 쓴다."""
    first = issue(w, "처음")
    a = issue(w, "이어서", parent_id=first)
    b = issue(w, "또 이어서", parent_id=a)
    w.conn.execute("UPDATE issue SET state='done', done_at=? WHERE id IN (?,?)", (pcs._stamp(NOW - 3600), first, a))
    w.conn.commit()
    return a, b


def test_the_chain_row_takes_the_first_member_in_the_line(w):
    a, b = chain(w)
    session_run(w, a, 5 * 60)                             # 닫힌 처음 이슈의 시험
    r = row(w, b)
    assert set(r["member_ids"]) == {a, b}
    assert r["line_words"]["iid"] == a and f'href="/merge#line-{a}"' in fv.value_table(r)


def _runs(w, a, b):
    """뒤 구성원의 시험이 돌고 앞 구성원은 기다린다."""
    lead(w, issue=issue(w, "남"))
    w.merge(issue=a, came=NOW - 4 * 60)
    session_run(w, b, 5 * 60, pc="tower")
    return b, "tower 에서 시험 도는 중 · 5분째"


def _is_called(w, a, b):
    """뒤 구성원은 불렸고 앞 구성원은 기다린다."""
    rid, _ = w.merge(issue=b, came=NOW - 10 * 60)
    w.tick()
    w.merge(issue=a, came=NOW - 60)
    (r,) = [r for r in linestate.read(w.conn, now=NOW)["running"] if b in r["issue_ids"]]
    assert r["state"] == "called"
    return b, f"{r['pc']} 에서 시험 시작하는 중"


def _front_number(w, a, b):
    """둘 다 기다리면 앞 번호의 것 — 뒤 구성원이 먼저 왔다."""
    lead(w, issue=issue(w, "남"))
    w.merge(issue=b, came=NOW - 10 * 60)
    w.merge(issue=a, came=NOW - 60)
    return b, "시험 줄 1번째 · 같은 저장소 앞 요청을 기다림 · 10분째"


@pytest.mark.parametrize("case", [_runs, _is_called, _front_number])
def test_the_chain_row_speaks_for_the_member_that_is_furthest(w, case):
    a, b = chain(w)
    iid, why = case(w, a, b)
    r = row(w, b)
    assert r["member_ids"] == [a, b]
    assert (r["line_words"]["iid"], r["why"]) == (iid, why)


def test_the_list_reads_the_line_once_and_without_writing(w, monkeypatch, tmp_path):
    saved(w, monkeypatch, tmp_path, ts=NOW)                # 미리 짓기 프로세스는 표본 스레드가 없어 `pcs.json` 을 읽는다
    files, real_state = [], pcs.read_state
    monkeypatch.setattr(pcs, "read_state", lambda *a: files.append(1) or real_state(*a))
    for n in range(3):
        session_run(w, issue(w, f"i{n}"), 60)
    calls, real = [], linestate.read
    monkeypatch.setattr(linestate, "read", lambda *a, **k: calls.append(1) or real(*a, **k))
    w.conn.execute("PRAGMA query_only=1")                  # 미리 짓기 프로세스의 연결
    rows = flow.rows(**{k: v for k, v in flow.collect(w.conn, now=AT, branches=False).items() if k not in ("notes", "stale")})
    assert len(calls) == 1 and files
    assert [r["why"] for r in rows if r.get("line_words")] == ["lg 에서 시험 도는 중 · 1분째"] * 3


def test_broken_words_do_not_kill_the_list(w, monkeypatch, capsys):
    iid = issue(w)
    session_run(w, iid, 60)

    def boom(*a):
        raise KeyError("x")
    monkeypatch.setattr(flow.linewords, "issue_words", boom)
    assert not row(w, iid).get("line_words")
    assert "KeyError" in capsys.readouterr().err
