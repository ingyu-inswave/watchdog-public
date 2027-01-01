"""폰 알림에서 바로 답할 수 있는 결정 고르기와 알림 칸 `ask`(이슈 #20790 판 1)."""
import json
import threading
import time

import pytest

import apppush
import batch
import decisions
import defaults
import disposition
import migrate
import phoneanswer
import tracker
import work

A = "lg 에도 보낸다 (권장) — 두 PC 가 함께 돈다"
B = "타워에만 둔다 — 지금과 같다"
TEXT = f"[결정 필요] 시험을 어디로 보낼까 — 타워가 바쁘다 — 낮에만 그렇다 · 1) {A} · 2) {B} · 기본값(답 없으면): 1"


def _put(conn, text=TEXT, *, tags="", **over):
    """`[결정 필요]` 한 줄을 운영과 같은 해석기로 넣고 그 행을 돌려준다. `over` 는 해석한 칸을 덮는다."""
    iid = tracker.create(conn, "이슈", size="S", tags=tags)
    got = tracker.parse_decision(text)
    kw = {k: got[k] for k in ("title", "body", "options", "default_opt", "default_note")}
    return tracker.get_decision(conn, tracker.add_decision(conn, iid, **{**kw, **over}))


def _ask(conn, row, body=""):
    return phoneanswer.ask(conn, f"/decisions?d={row['id']}", body)


def _opts(*opts, title="시험을 어디로 보낼까", default=1):
    return (f"[결정 필요] {title} — 배경 · " + " · ".join(f"{n}) {o}" for n, o in enumerate(opts, 1))
            + (f" · 기본값(답 없으면): {default}" if default else ""))


def test_ask_shape(conn):
    row = _put(conn)
    got = _ask(conn, row)
    assert got == {"d": row["id"], "n": row["issue_id"], "k": phoneanswer.mark(row), "q": "시험을 어디로 보낼까",
                   "bg": "타워가 바쁘다", "o": ["lg 에도 보낸다", "타워에만 둔다"], "r": 1, "w": 1}
    assert list(got) == ["d", "n", "k", "q", "bg", "o", "r", "w"]
    assert got["r"] == row["default_opt"] and len(got["k"]) == 16


def test_recommended_beats_default(conn):
    row = _put(conn, _opts("가", "나 (권장)"))
    assert row["default_opt"] == 1 and _ask(conn, row)["r"] == 2


def test_status_quo_default_recommends_nothing(conn):
    row = _put(conn, _opts("가", "나"), default_opt=3)
    assert tracker.decision_options(row)[2].startswith(tracker.STATUS_QUO_PREFIX)
    got = _ask(conn, row)
    assert (got["o"], got["r"]) == (["가", "나"], 0)


LONG = "아주 긴 물음 " * 9 + "어디로 보낼까"
SQ = tracker.STATUS_QUO_LABEL
NOT = {
    "기본값 없음": ("숫자 기본값", lambda c: _put(c, _opts("가", "나", default=0))),
    "기본값이 보기 밖": ("숫자 기본값", lambda c: _put(c, _opts("가", "나"), default_opt=9)),
    "경계 낱말": ("경계 결정", lambda c: _put(c, _opts("가", "나", title="이번 판 합격선"))),
    "묶음": ("묶은", lambda c: _put(c, _opts("접근: 가 / 나", "자리: 다 / 라"))),
    "승인": ("승인 카드", lambda c: _put(c, _opts("가", "나"), options=["이대로 만든다", tracker.APPROVE_FIX_LABEL])),
    "비밀값": ("비밀값", lambda c: _put(c, _opts("가", "나"), options=[tracker.SECRET_PUT_LABEL, "안 넣는다", "나중에"])),
    "위험 낱말 제목": ("위험", lambda c: _put(c, _opts("가", "나", title="운영 서버를 어디로"))),
    "위험 낱말 보기": ("위험", lambda c: _put(c, _opts("가", "나 — 옛 표를 삭제한다"))),
    "위험 태그": ("위험", lambda c: _put(c, tags="관제소, Deploy")),
    "보기 하나": ("둘에서 넷", lambda c: _put(c, _opts("가", "나"), options=["가"])),
    "보기 다섯": ("둘에서 넷", lambda c: _put(c, _opts("가", "나", "다", "라", "마"))),
    "같은 머리글": ("머리글", lambda c: _put(c, _opts("보낸다 — 지금", "보낸다 — 밤에"))),
    "빈 머리글": ("머리글", lambda c: _put(c, _opts("가", "나"), options=["가", "=> 나"])),
    "잘린 제목": ("잘렸다", lambda c: _put(c, _opts("가", "나", title=LONG))),
    "괄호에서 잘린 제목": ("잘렸다", lambda c: _put(c, _opts("가", "나", title="어디로 보낼까 (" + LONG + ")"))),
    "붙여 쓴 가운뎃점에서 잘린 제목": ("잘렸다", lambda c: _put(c, _opts("가", "나", title="타워·lg 가운데 어디로"))),
    "본문이 제목으로 시작하지 않음": ("잘렸다", lambda c: _put(c, title="딴 제목")),
    "현 상태 유지가 가운데": ("마지막 보기", lambda c: _put(c, _opts("가", "나"), options=["가", SQ, "나"])),
}


@pytest.mark.parametrize("why", NOT)
def test_not_for(conn, why):
    want, put = NOT[why]
    row = put(conn)
    assert want in phoneanswer.why_not(conn, row)
    assert _ask(conn, row) is None


def test_not_for_promote(conn):
    row = _put(conn)
    assert _ask(conn, row)
    conn.execute("CREATE TABLE IF NOT EXISTS promote_ask (did INTEGER PRIMARY KEY, issue_id INTEGER NOT NULL, at TEXT NOT NULL)")
    conn.execute("INSERT INTO promote_ask VALUES(?,?,'t')", (row["id"], row["issue_id"]))
    assert _ask(conn, row) is None
    assert _ask(conn, _put(conn, _opts("가", "나", title=decisions.PROMOTE_ASK_TITLE))) is None      # 표를 못 읽어도 제목으로


def test_not_for_teammate_ask(conn):
    row = _put(conn)
    conn.execute("CREATE TABLE IF NOT EXISTS team_ask (issue_id INTEGER PRIMARY KEY)")
    conn.execute("INSERT INTO team_ask(issue_id) VALUES(?)", (row["issue_id"],))
    assert tracker.is_ask(conn, row["issue_id"]) and _ask(conn, row) is None


def test_not_for_others_team_issue(conn, monkeypatch):
    row = _put(conn)
    monkeypatch.setattr(tracker, "is_mine", lambda c, iid: False)
    assert _ask(conn, row) is None


def test_not_for_answered(conn):
    row = _put(conn)
    conn.execute("UPDATE issue_decision SET state='answered' WHERE id=?", (row["id"],))
    assert _ask(conn, row) is None


def test_risk_in_question_past_cut_title(conn):
    row = _put(conn, "[결정 필요] 다음 차례 · 운영 DB 를 지울까 — 1) 지운다 2) 둔다 기본값: 1")
    assert row["title"] == "다음 차례" and "위험" in phoneanswer.why_not(conn, row)      # 제목만 보면 놓친다


@pytest.mark.parametrize("after,whole", [(" · 낮에만 보낼까 — 1) 가 2) 나 기본값: 1", False), (" · 기본값 정책을 바꿀까 — 1) 가 2) 나 기본값: 1", False),
                                         (" · 1) 가 · 2) 나 · 기본값(답 없으면): 1", True), (" — 배경 · 1) 가 · 2) 나 · 기본값: 1", True)])
def test_middle_dot_cuts_question(conn, after, whole):
    row = _put(conn, "[결정 필요] 다음 차례" + after)
    assert row["title"] == "다음 차례" and phoneanswer.why_not(conn, row) == ("" if whole else "제목이 잘렸다")


def test_default_clause_right_after_title(conn):
    row = _put(conn, "[결정 필요] 다음 차례 · 기본값(답 없으면): 1", options=["가", "나"], default_opt=1)
    assert row["title"] == "다음 차례" and phoneanswer.why_not(conn, row) == ""


def test_no_c1_control(conn):
    got = _ask(conn, _put(conn, "[결정 필요] 어디\x9f로 — 배\x80경 · 1) 가\x9b나 · 2) 다 · 기본값: 1"))
    assert (got["q"], got["bg"], got["o"]) == ("어디 로", "배 경", ["가 나", "다"])               # 앱은 하나만 있어도 칸을 통째로 버린다


@pytest.mark.parametrize("url", ["", None, "/issues/3", "/decisions", "/secret/{d}", "/decisions?d={d}&o=1", "/decisions?d=x",
                                 "/decisions?d={d}\n", "/decisions?d=99999", "/decisions?d=" + "9" * 30,
                                 "https://tower.example/decisions?d={d}"])
def test_only_app_path(conn, url):
    row = _put(conn)
    assert phoneanswer.ask(conn, url and url.replace("{d}", str(row["id"]))) is None


def test_register_card_ignores_risk(conn):
    row = _put(conn, _opts("이 판에서 이어서 고친다", "등록만", title=f"{disposition.SELF_TITLE} 배포가 비밀 값을 삭제한다"), tags="db")
    assert _ask(conn, row)["o"] == ["이 판에서 이어서 고친다", "등록만"]


def test_four_options(conn):
    assert _ask(conn, _put(conn, _opts("가", "나", "다", "라", default=4)))["r"] == 4


def test_warn_line_is_bg(conn):
    row = _put(conn)
    assert _ask(conn, row, "15분 뒤 기본값으로 확정된다\n→ 결정 카드")["bg"] == "15분 뒤 기본값으로 확정된다"
    assert _ask(conn, row, "결정 제목\n15분 뒤 기본값으로 확정된다")["bg"] == "타워가 바쁘다"


def test_bg_is_cut_and_may_be_empty(conn):
    assert _ask(conn, _put(conn, TEXT.replace("타워가 바쁘다", "가" * 300)))["bg"] == "가" * 200
    assert _ask(conn, _put(conn, TEXT.replace("타워가 바쁘다 — 낮에만 그렇다 · ", "")))["bg"] == ""


def test_head_drops_effect(conn):
    row = _put(conn, options=[A, "타워에만 둔다=>지금과 같다", "긴 보기는 구분자가 콜론일 때도 앞만 쓴다: 뒤에 붙는 설명이 아주 길어도 마찬가지다"])
    assert phoneanswer.heads(row) == ["lg 에도 보낸다", "타워에만 둔다", "긴 보기는 구분자가 콜론일 때도 앞만 쓴다"]


def test_mark_changes_with_options(conn):
    row = dict(_put(conn))
    k = phoneanswer.mark(row)
    assert k == phoneanswer.mark(dict(row, state="answered", options=json.dumps(json.loads(row["options"]))))   # 적는 꼴만 다르면 같다
    assert k != phoneanswer.mark(dict(row, title="딴 제목"))
    assert k != phoneanswer.mark(dict(row, options=json.dumps([A, B + " 더", SQ])))
    assert k != phoneanswer.mark(dict(row, options=json.dumps([B, A, SQ])))


def test_off(conn):
    row = _put(conn)
    assert phoneanswer.on(conn) is True and _ask(conn, row)
    defaults.put(conn, "app.answer", "0")
    assert phoneanswer.on(conn) is False and _ask(conn, row) is None


def test_watch_off_keeps_phone_buttons(conn):
    """시계 답하기만 끄면 `w` 만 빠지고 나머지 칸은 그대로다. 폰의 답하기를 끄면 시계 설정과 상관없이 칸이 없다."""
    row = _put(conn)
    full = _ask(conn, row)
    defaults.put(conn, "app.answer_watch", "0")
    assert _ask(conn, row) == {k: v for k, v in full.items() if k != "w"} and full["w"] == 1
    defaults.put(conn, "app.answer_watch", "1")
    defaults.put(conn, "app.answer", "0")
    assert _ask(conn, row) is None


# ── 들고 있기와 되돌리기(판 2) ─────────────────────────────────────────────────

PHONE, NOW = 3, 1_800_000_000.0
ONCE, ONCE2 = "once-0001", "once-0002"
HEAD = "lg 에도 보낸다"


@pytest.fixture
def armed(monkeypatch):
    got = []
    monkeypatch.setattr(phoneanswer, "arm", got.append)
    return got


def _press(row, o=1, once=ONCE, **over):
    return {"d": row["id"], "k": phoneanswer.mark(row), "o": o, "once": once, **over}


def _hold(conn, row, o=1, once=ONCE, *, phone=PHONE, now=NOW, **over):
    return phoneanswer.hold(conn, phone, _press(row, o, once, **over), now=now)


def _undo(conn, row, once=ONCE, *, phone=PHONE, now=NOW):
    return phoneanswer.undo(conn, phone, {"d": row["id"], "once": once}, now=now)


def _rows(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM app_answer ORDER BY id")]


def _set_state(conn, state):
    conn.execute("UPDATE app_answer SET state=?", (state,))
    conn.commit()


def _answer_elsewhere(conn, row, answer="타워에만 둔다"):
    assert tracker.answer_decision(conn, row["id"], answer=answer, by="user", expect_state="open")


def test_hold_keeps_the_answer(conn, armed):
    row = _put(conn)
    assert _hold(conn, row, 2) == (200, {"state": "hold", "left": 10_000, "t": "타워에만 둔다"})
    [r] = _rows(conn)
    assert (r["did"], r["phone_id"], r["opt"], r["once"], r["due"], r["state"]) == (row["id"], PHONE, 2, ONCE, NOW + 10, "hold")
    assert armed == [NOW + 10] and not conn.in_transaction
    assert tracker.get_decision(conn, row["id"])["state"] == "open"


def test_same_once_twice_is_one_row(conn, armed):
    row = _put(conn)
    _hold(conn, row)
    assert _hold(conn, row, now=NOW + 4) == (200, {"state": "hold", "left": 6_000, "t": HEAD})
    assert _hold(conn, row, now=NOW + 40)[1]["left"] == 0
    assert len(_rows(conn)) == 1 and armed == [NOW + 10]


@pytest.mark.parametrize("state,want", [("give", (200, {"state": "done"})), ("done", (200, {"state": "done"})),
                                        ("undone", (200, {"state": "undone", "open": True})),
                                        ("lost", (409, {"error": "answered", "said": ""}))])
def test_same_once_tells_the_state(conn, armed, state, want):
    row = _put(conn)
    _hold(conn, row)
    _set_state(conn, state)
    assert _hold(conn, row) == want


def test_same_once_after_setting_off_still_tells_the_state(conn, armed):
    row = _put(conn)
    _hold(conn, row)
    defaults.put(conn, "app.answer", "0")
    assert _hold(conn, row)[1]["state"] == "hold"


BAD_HOLD = {"d 없음": {"d": None}, "d 글": {"d": "1"}, "d 참": {"d": True}, "d 0": {"d": 0}, "d 너무 큼": {"d": 2 ** 63},
            "k 수": {"k": 1}, "k 없음": {"k": None}, "o 글": {"o": "1"}, "o 0": {"o": 0}, "o 참": {"o": True},
            "o 가 보기 밖": {"o": 3}, "once 짧음": {"once": "a" * 7}, "once 긺": {"once": "a" * 65},
            "once 빈칸": {"once": "once 0001"}, "once 줄바꿈": {"once": "once-0001\n"}, "once 수": {"once": 12345678}}


@pytest.mark.parametrize("why", BAD_HOLD)
def test_hold_input(conn, armed, why):
    assert _hold(conn, _put(conn), **BAD_HOLD[why]) == (400, {"error": "input"})
    assert _rows(conn) == [] and armed == []


def _off(conn, row):
    defaults.put(conn, "app.answer", "0")
    return {}


CHANGED = {"설정 끔": _off, "지문이 다름": lambda c, r: {"k": "0" * 16}, "없는 결정": lambda c, r: {"d": 999_999},
           "3절에 안 맞음": lambda c, r: c.execute("UPDATE issue SET tags='deploy' WHERE id=?", (r["issue_id"],)) and c.commit() or {}}


@pytest.mark.parametrize("why", CHANGED)
def test_hold_changed(conn, armed, why):
    row = _put(conn)
    press = _press(row)
    press.update(CHANGED[why](conn, row))
    assert phoneanswer.hold(conn, PHONE, press, now=NOW) == (409, {"error": "changed"})
    assert _rows(conn) == [] and armed == []


@pytest.mark.parametrize("state,said", [("answered", "타워에만 둔다"), ("expired", ""), ("dropped", ""), ("carried", "")])
def test_hold_closed_decision(conn, armed, state, said):
    row = _put(conn)
    _answer_elsewhere(conn, row)
    conn.execute("UPDATE issue_decision SET state=? WHERE id=?", (state, row["id"]))
    conn.commit()
    assert _hold(conn, row) == (409, {"error": "answered", "said": said})
    assert _rows(conn) == [] and armed == []


def test_second_press_while_held(conn, armed):
    row = _put(conn)
    _hold(conn, row, 1)
    assert _hold(conn, row, 2, ONCE2) == (409, {"error": "answered", "said": HEAD})
    assert [r["opt"] for r in _rows(conn)] == [1] and armed == [NOW + 10] and not conn.in_transaction


@pytest.mark.parametrize("state", ["hold", "give"])
def test_two_phones_one_hold(conn, armed, state):
    row = _put(conn)
    _hold(conn, row, 2)
    _set_state(conn, state)
    assert _hold(conn, row, 1, ONCE, phone=PHONE + 1) == (409, {"error": "answered", "said": "타워에만 둔다"})
    assert len(_rows(conn)) == 1


def test_once_belongs_to_a_phone(conn, armed):
    a, b = _put(conn), _put(conn)
    assert _hold(conn, a)[0] == 200 and _hold(conn, b, phone=PHONE + 1)[0] == 200
    assert _undo(conn, b, phone=PHONE + 1)[0] == 200
    assert [r["state"] for r in _rows(conn)] == ["hold", "undone"]


def test_undo_drops_the_hold_and_frees_the_decision(conn, armed):
    row = _put(conn)
    _hold(conn, row)
    assert _undo(conn, row) == (200, {"state": "undone", "open": True})
    assert _undo(conn, row) == (200, {"state": "undone", "open": True})
    assert [r["state"] for r in _rows(conn)] == ["undone"] and not conn.in_transaction
    assert _hold(conn, row, 2, ONCE2)[0] == 200


def test_undo_before_answer_blocks_it(conn, armed):
    row = _put(conn)
    assert _undo(conn, row) == (200, {"state": "undone", "open": True})
    assert _hold(conn, row) == (200, {"state": "undone", "open": True})
    [r] = _rows(conn)
    assert (r["did"], r["opt"], r["due"], r["state"]) == (row["id"], 0, 0, "undone") and armed == []
    assert phoneanswer.waiting(conn, row["id"], now=NOW) is False


def test_undo_says_not_open_when_answered_elsewhere(conn, armed):
    row = _put(conn)
    _hold(conn, row)
    _answer_elsewhere(conn, row)
    want = (200, {"state": "undone", "open": False, "said": "타워에만 둔다"})       # 무엇으로 답했는지도 폰에 말한다
    assert _undo(conn, row) == want
    assert _hold(conn, row) == want


def test_phone_cut_off_drops_held_answer(conn, armed):
    """잃어버린 폰을 끊으면 그 폰이 누르고 아직 안 넘어간 답도 버린다. 다른 폰의 답은 그대로다."""
    import applink
    ids = [conn.execute("INSERT INTO app_phone(label,hash,seal_key,created) VALUES('폰',?,'k','2026-12-29T00:00:00')", (h,)).lastrowid
           for h in ("a", "b")]
    conn.commit()
    mine, other = _put(conn), _put(conn)
    _hold(conn, mine, phone=ids[0])
    _hold(conn, other, phone=ids[1])
    assert applink.off(conn, ids[0]) is True
    assert [(r["phone_id"], r["state"]) for r in _rows(conn)] == [(ids[0], "undone"), (ids[1], "hold")]


@pytest.mark.parametrize("state,want", [("give", (409, {"error": "late"})), ("done", (409, {"error": "late"})),
                                        ("lost", (200, {"state": "undone", "open": True}))])
def test_undo_after_hold_is_over(conn, armed, state, want):
    row = _put(conn)
    _hold(conn, row)
    _set_state(conn, state)
    assert _undo(conn, row) == want
    assert [r["state"] for r in _rows(conn)] == [state]


def test_undo_unknown_decision(conn):
    assert phoneanswer.undo(conn, PHONE, {"d": 999_999, "once": ONCE}, now=NOW) == (200, {"state": "undone", "open": False})
    assert [r["did"] for r in _rows(conn)] == [999_999]


@pytest.mark.parametrize("data", [{}, {"d": 1}, {"once": ONCE}, {"d": "1", "once": ONCE}, {"d": 0, "once": ONCE},
                                  {"d": 1, "once": "짧다"}, {"d": True, "once": ONCE}])
def test_undo_input(conn, data):
    assert phoneanswer.undo(conn, PHONE, data) == (400, {"error": "input"})
    assert _rows(conn) == []


def _meanwhile(monkeypatch, act):
    """`hold` 가 판정하는 사이에 다른 연결이 `act(conn)` 를 마친다 — 두 요청이 겹친 꼴."""
    real = phoneanswer.why_not

    def judged(conn, row):
        other = tracker.connect()
        try:
            monkeypatch.setattr(phoneanswer, "why_not", real)
            act(other)
        finally:
            other.close()
        return real(conn, row)

    monkeypatch.setattr(phoneanswer, "why_not", judged)


@pytest.mark.parametrize("act,want,states", [
    (lambda c, r: _undo(c, r), (200, {"state": "undone", "open": True}), ["undone"]),
    (lambda c, r: _hold(c, r), (200, {"state": "hold", "left": 10_000, "t": HEAD}), ["hold"]),
    (lambda c, r: _hold(c, r, 2, ONCE2), (409, {"error": "answered", "said": "타워에만 둔다"}), ["hold"]),
], ids=["되돌리기", "같은 누름", "다른 누름"])
def test_overlapping_requests(conn, armed, monkeypatch, act, want, states):
    row = _put(conn)
    _meanwhile(monkeypatch, lambda other: act(other, row))
    assert _hold(conn, row) == want
    assert [r["state"] for r in _rows(conn)] == states and not conn.in_transaction


def _race(*calls):
    """`calls` 를 저마다 제 연결을 든 줄기에서 함께 부른다 → 답들."""
    gate, out = threading.Barrier(len(calls)), [None] * len(calls)

    def run(i, call):
        c = tracker.connect()
        try:
            gate.wait(10)
            out[i] = call(c)
        finally:
            c.close()

    threads = [threading.Thread(target=run, args=(i, call)) for i, call in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    return out


def test_hold_and_undo_race_ends_undone(conn, armed):
    row = _put(conn)
    for i in range(20):
        once = f"race-{i:04d}"
        got = _race(lambda c: _hold(c, row, once=once), lambda c: _undo(c, row, once))
        assert got[1] == (200, {"state": "undone", "open": True}) and got[0][1]["state"] in ("hold", "undone")
    assert {r["state"] for r in _rows(conn)} == {"undone"} and len(_rows(conn)) == 20


def test_two_presses_race_one_wins(conn, armed):
    row = _put(conn)
    for i in range(10):
        a, b = f"race-a-{i:04d}", f"race-b-{i:04d}"
        got = _race(lambda c: _hold(c, row, 1, a), lambda c: _hold(c, row, 2, b))
        assert sorted(code for code, _ in got) == [200, 409]
        _undo(conn, row, a if got[0][0] == 200 else b)


def test_waiting(conn, armed):
    row = _put(conn)
    assert phoneanswer.waiting(conn, row["id"], now=NOW) is False
    _hold(conn, row)
    for state, want in (("hold", True), ("give", True), ("done", False), ("undone", False), ("lost", False)):
        _set_state(conn, state)
        assert phoneanswer.waiting(conn, row["id"], now=NOW) is want, state
    _set_state(conn, "hold")
    assert phoneanswer.waiting(conn, row["id"], now=NOW + 10 + 3599) is True
    assert phoneanswer.waiting(conn, row["id"], now=NOW + 10 + 3600) is False


def test_old_finished_rows_are_purged(conn, armed):
    old, stuck, fresh = _put(conn), _put(conn), _put(conn)
    for n, state in enumerate(("done", "undone", "lost")):
        _hold(conn, old, once=f"old-{n}-000")
        conn.execute("UPDATE app_answer SET state=? WHERE once=?", (state, f"old-{n}-000"))
        conn.commit()
    _hold(conn, stuck, once="stuck-000")
    _hold(conn, fresh, once=ONCE, now=NOW + 15 * 86400)
    assert [r["once"] for r in _rows(conn)] == ["stuck-000", ONCE]


def test_renumbered_and_promoted_did(conn, armed):
    # 팀 서버 번호를 받은 결정 — 옛 알림의 번호는 대응표로 잇는다
    row = _put(conn)
    temp = 10 ** 9
    migrate.ensure_map(conn)
    migrate.map_put(conn, "decision", temp, row["id"])
    conn.commit()
    assert phoneanswer.live_row(conn, temp)["id"] == row["id"]
    assert _hold(conn, row, d=temp)[0] == 200
    assert [r["did"] for r in _rows(conn)] == [row["id"]]
    assert phoneanswer.undo(conn, PHONE, {"d": temp, "once": ONCE}, now=NOW) == (200, {"state": "undone", "open": True})
    # 팀으로 올라간 이슈 — 옛 번호의 답은 팀 이슈 쪽 결정에 간다
    old, new = _put(conn), _put(conn)
    migrate.map_put(conn, "seal", old["issue_id"], new["issue_id"], {"url": f"/issues/{new['issue_id']}"})
    migrate.map_put(conn, "decision", old["id"], new["id"])
    conn.commit()
    assert phoneanswer.live_row(conn, old["id"])["id"] == new["id"]
    assert _hold(conn, old, once=ONCE2)[0] == 200
    assert _rows(conn)[-1]["did"] == new["id"]
    assert phoneanswer.live_row(conn, 999_999) is None


def _renumbered(conn, old, new):
    """결정 `old` 가 `new` 번호를 받은 꼴 — 옛 행은 없고 대응표가 잇는다."""
    conn.execute("DELETE FROM issue_decision WHERE id=?", (old["id"],))
    migrate.map_put(conn, "decision", old["id"], new["id"])
    conn.commit()


def test_other_press_undone_before_we_look_again(conn, armed, monkeypatch):
    """내 누름이 다른 누름에 막혔는데 그 누름이 그새 되돌려졌다 — 「이미 답했다」가 아니라 다시 넣는다."""
    row, real = _put(conn), phoneanswer._once_row

    def press_then_undo(other):
        assert _hold(other, row, 2, ONCE2)[0] == 200

        def undo_first(c, phone, once):
            monkeypatch.setattr(phoneanswer, "_once_row", real)
            third = tracker.connect()
            try:
                assert _undo(third, row, ONCE2)[0] == 200
            finally:
                third.close()
            return real(c, phone, once)

        monkeypatch.setattr(phoneanswer, "_once_row", undo_first)

    _meanwhile(monkeypatch, press_then_undo)
    assert _hold(conn, row) == (200, {"state": "hold", "left": 10_000, "t": HEAD})
    assert [(r["once"], r["state"]) for r in _rows(conn)] == [(ONCE2, "undone"), (ONCE, "hold")]
    assert len(_jobs(conn)) == 2 and not conn.in_transaction


@pytest.mark.parametrize("taken", [False, True], ids=["빈 자리", "다른 폰이 든 자리"])
def test_number_changes_while_holding(conn, armed, monkeypatch, taken):
    """판정하는 사이 결정 번호가 바뀌었다 — 새 번호로 적는다. 새 번호를 다른 폰이 먼저 들었으면 그 답을 말한다."""
    old, new = _put(conn), _put(conn)
    migrate.ensure_map(conn)

    def renumber(other):
        _renumbered(other, old, new)
        if taken:
            assert _hold(other, new, 2, ONCE2, phone=PHONE + 1)[0] == 200

    _meanwhile(monkeypatch, renumber)
    got = _hold(conn, old)
    if taken:
        assert got == (409, {"error": "answered", "said": "타워에만 둔다"})
        assert [(r["did"], r["once"]) for r in _rows(conn)] == [(new["id"], ONCE2)]
    else:
        assert got == (200, {"state": "hold", "left": 10_000, "t": HEAD})
        assert [r["did"] for r in _rows(conn)] == [new["id"]]
        assert phoneanswer.waiting(conn, new["id"], now=NOW) is True
    assert not conn.in_transaction


def test_move_takes_finished_rows_and_the_live_one(conn, armed):
    old, new = _put(conn), _put(conn)
    _held(conn, new, once="done-0001", now=NOW)
    _set_state(conn, "done")
    _held(conn, old, once="undo-0001", now=NOW)
    _undo(conn, old, "undo-0001")
    _held(conn, old, now=NOW)
    phoneanswer.move(conn, {old["id"]: new["id"]})
    assert [(r["did"], r["state"]) for r in _rows(conn)] == [(new["id"], "done"), (new["id"], "undone"), (new["id"], "hold")]
    assert not conn.in_transaction


@pytest.mark.parametrize("first", ["옛 번호", "새 번호"])
@pytest.mark.parametrize("second_opt", [1, 2], ids=["같은 보기", "다른 보기"])
def test_move_with_two_live_presses(conn, armed, told, resumed, first, second_opt):
    """두 번호에 든 누름이 다 살아 있다 — 먼저 누른 쪽이 새 번호를 갖고, 뒤의 것은 지우지 않고 넘길 때 가른다."""
    old, new = _put(conn), _put(conn)
    a, b = (old, new) if first == "옛 번호" else (new, old)
    _held(conn, a, 1, ONCE)
    assert _hold(conn, b, second_opt, ONCE2, phone=PHONE + 1, now=T + 1)[0] == 200
    migrate.ensure_map(conn)
    _renumbered(conn, old, new)
    phoneanswer.move(conn, {old["id"]: new["id"]})
    phoneanswer.move(conn, {old["id"]: new["id"]})                      # 다음 바퀴가 또 불러도 같다
    assert [(r["did"], r["once"], r["state"]) for r in _rows(conn)] == [
        (new["id"], ONCE, "hold"), (old["id"], ONCE2, "hold")]
    assert phoneanswer.flush(now=T + 12) == 1
    assert tracker.get_decision(conn, new["id"])["answer_opt"] == 1
    assert _states(conn) == ["done", "done" if second_opt == 1 else "lost"]
    assert [(n["phone"], n["title"]) for n in told] == ([] if second_opt == 1 else [(PHONE + 1, phoneanswer.ANSWERED)])


def test_number_changes_while_saving(conn, armed, told, resumed, monkeypatch):
    """저장하려 읽은 번호가 쓰기 전에 바뀌었다 — 「넣지 못했다」로 닫지 않고 다음에 새 번호로 넘긴다."""
    old, new = _put(conn), _put(conn)
    _held(conn, old)
    migrate.ensure_map(conn)
    real = phoneanswer._save

    def renumber_first(did, opt):
        monkeypatch.setattr(phoneanswer, "_save", real)
        other = tracker.connect()
        try:
            _renumbered(other, old, new)
        finally:
            other.close()
        return real(did, opt)

    monkeypatch.setattr(phoneanswer, "_save", renumber_first)
    assert phoneanswer.flush(now=T + 11) == 0 and _states(conn) == ["give"] and told == []
    assert phoneanswer.flush(now=T + 12) == 1 and _states(conn) == ["done"]
    assert tracker.get_decision(conn, new["id"])["answer_opt"] == 1


# ── 넘기기(판 3) ──────────────────────────────────────────────────────────────

T = time.time()                                # 기록 줄의 때와 견주므로 넘기기 시험은 지금 시각으로 잰다


@pytest.fixture
def told(monkeypatch):
    got = []
    monkeypatch.setattr(apppush, "tell", lambda phone_id, **kw: got.append({"phone": phone_id, **kw}))
    return got


@pytest.fixture
def resumed(monkeypatch):
    got = []
    monkeypatch.setattr(batch, "resume_on_decision", lambda conn, iid, **kw: got.append((iid, kw)) or ("", ""))
    return got


def _held(conn, row, o=1, once=ONCE, now=T):
    assert _hold(conn, row, o, once, now=now)[0] == 200


def _states(conn):
    return [r["state"] for r in _rows(conn)]


def _decision_logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith("[결정] ")]


def _jobs(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM work WHERE kind='app_answer' ORDER BY id")]


def test_flush_saves_and_logs(conn, armed, told, resumed):
    row = _put(conn)
    _held(conn, row, 2)
    assert phoneanswer.flush(now=T + 11) == 1
    got = tracker.get_decision(conn, row["id"])
    assert (got["state"], got["answer_opt"], got["answered_by"]) == ("answered", 2, "user")
    logs = [r for r in tracker.logs(conn, row["issue_id"]) if r["text"].startswith("[결정] ")]
    assert [(r["src_kind"], r["src_detail"], r["src_session"]) for r in logs] == [("web", f"폰 알림 답 {row['id']}", "")]
    assert [(i, kw["by"], kw["source"]) for i, kw in resumed] == [(row["issue_id"], "user", "answer")]
    assert _states(conn) == ["done"] and told == [] and armed == [T + 10]
    assert phoneanswer.flush(now=T + 12) == 0 and len(resumed) == 1


def test_flush_gives_the_thread_its_source_back(conn, armed, told, resumed):
    _held(conn, _put(conn))
    tracker.set_src("cli", "x", "abcd1234")
    try:
        phoneanswer.flush(now=T + 11)
        assert tracker.src_planted() == ("cli", "x", "abcd1234")
    finally:
        tracker.clear_src()
    _held(conn, _put(conn), once=ONCE2)
    phoneanswer.flush(now=T + 11)
    assert tracker.src_planted() == ("", "", "")


def test_not_before_due(conn, armed, told, resumed):
    row = _put(conn)
    _held(conn, row)
    armed.clear()
    assert phoneanswer.flush(now=T + 9.9) == 0
    assert _states(conn) == ["hold"] and tracker.get_decision(conn, row["id"])["state"] == "open"
    assert armed == [T + 10]                                       # 남은 답의 때로 다시 건다


def test_undone_is_never_saved(conn, armed, told, resumed):
    row = _put(conn)
    _held(conn, row)
    assert _undo(conn, row)[1]["state"] == "undone"
    assert phoneanswer.flush(now=T + 11) == 0
    assert tracker.get_decision(conn, row["id"])["state"] == "open" and _states(conn) == ["undone"] and told == []


def test_undo_between_read_and_claim(conn, armed, told, resumed):
    """때가 된 행을 읽은 뒤, 잡기 전에 되돌리기가 닿는다."""
    row = _put(conn)
    _held(conn, row)
    r = conn.execute("SELECT * FROM app_answer").fetchone()
    assert _undo(conn, row)[0] == 200
    assert phoneanswer._give(conn, r, T + 11, []) == 0
    assert tracker.get_decision(conn, row["id"])["state"] == "open" and _states(conn) == ["undone"]


def test_undo_races_flush(conn, armed, told, resumed):
    for i in range(15):
        row, once = _put(conn), f"race-{i:04d}"
        _held(conn, row, once=once)
        n, (code, obj) = _race(lambda c: phoneanswer.flush(now=T + 11), lambda c: _undo(c, row, once))
        state = tracker.get_decision(conn, row["id"])["state"]
        assert (n, code, state) in ((1, 409, "answered"), (0, 200, "open")), (n, code, obj, state)


def test_web_answer_wins(conn, armed, told, resumed):
    row = _put(conn)
    _held(conn, row)
    _answer_elsewhere(conn, row)
    assert phoneanswer.flush(now=T + 11) == 0
    got = tracker.get_decision(conn, row["id"])
    assert got["answer"] == "타워에만 둔다" and _states(conn) == ["lost"] and resumed == []
    assert _decision_logs(conn, row["issue_id"]) == []
    assert len(told) == 1
    note = told[0]
    assert (note["phone"], note["tag"], note["url"]) == (PHONE, f"wd.ans.{row['issue_id']}", f"/decisions?d={row['id']}")
    assert note["title"] == "이미 답한 결정이다" and "타워에만 둔다" in note["body"]
    phoneanswer.flush(now=T + 13)
    assert len(told) == 1


def test_web_answer_while_saving(conn, armed, told, resumed, monkeypatch):
    """넘기는 쪽이 열린 것을 읽은 뒤, 쓰기 전에 웹에서 답한다 — 판정은 쓰는 문장이 한다."""
    row = _put(conn)
    _held(conn, row)
    real = decisions._read_answer

    def late(*a, **kw):
        _answer_elsewhere(conn, row)
        return real(*a, **kw)
    monkeypatch.setattr(decisions, "_read_answer", late)
    assert phoneanswer.flush(now=T + 11) == 0
    assert tracker.get_decision(conn, row["id"])["answer"] == "타워에만 둔다"
    assert _states(conn) == ["lost"] and len(told) == 1 and resumed == []


@pytest.mark.parametrize("by", ["user", "default-auto"])
@pytest.mark.parametrize("late", [11, 5000])
def test_same_answer_from_elsewhere_is_done(conn, armed, told, resumed, by, late):
    """누가 답했든 같은 보기면 폰이 말한 「답을 보냈다」가 맞다 — 알리지 않는다. 늦게 넘기는 답도 같다."""
    row = _put(conn)
    _held(conn, row, 2)
    assert tracker.answer_decision(conn, row["id"], answer="2) 타워에만 둔다", answer_opt=2, by=by)
    assert phoneanswer.flush(now=T + late) == 0
    assert _states(conn) == ["done"] and told == [] and resumed == []
    assert tracker.get_decision(conn, row["id"])["answered_by"] == by


def test_same_answer_while_saving_is_done(conn, armed, told, resumed, monkeypatch):
    row = _put(conn)
    _held(conn, row)
    real = decisions._read_answer

    def late(*a, **kw):
        tracker.answer_decision(conn, row["id"], answer="1) 먼저", answer_opt=1, by="user")
        return real(*a, **kw)
    monkeypatch.setattr(decisions, "_read_answer", late)
    assert phoneanswer.flush(now=T + 11) == 0
    assert _states(conn) == ["done"] and told == [] and tracker.get_decision(conn, row["id"])["answer"] == "1) 먼저"


def test_other_option_from_elsewhere_is_lost(conn, armed, told, resumed):
    row = _put(conn)
    _held(conn, row, 2)
    assert tracker.answer_decision(conn, row["id"], answer="1) lg 에도 보낸다", answer_opt=1, by="user")
    phoneanswer.flush(now=T + 11)
    assert _states(conn) == ["lost"] and [n["title"] for n in told] == ["이미 답한 결정이다"]


def test_crash_between_answer_and_log(conn, armed, told, resumed, monkeypatch):
    """답은 커밋됐고 기록 줄은 못 썼다 — 줄이 없어도 답이 같으니 끝난 것이다."""
    row = _put(conn)
    _held(conn, row)
    with monkeypatch.context() as m:
        m.setattr(decisions, "_answer_log", lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
        with pytest.raises(KeyboardInterrupt):
            phoneanswer.flush(now=T + 11)
    assert _states(conn) == ["give"] and _decision_logs(conn, row["issue_id"]) == []
    assert phoneanswer.flush(now=T + 12) == 0
    assert _states(conn) == ["done"] and told == []


@pytest.mark.parametrize("web", [False, True])
def test_failed_log_line_keeps_the_answer_off_stderr(conn, armed, told, resumed, monkeypatch, capfd, web):
    """답을 저장한 뒤 기록 줄만 잠긴 DB 에 졌다 — 폰의 답이면 이슈 번호와 예외 종류만 남긴다. 웹의 답은 지금처럼 글을 남긴다."""
    row = _put(conn)
    _held(conn, row)
    real = tracker.add_log

    def locked(c, iid, text, **kw):
        if text.startswith("[결정] "):
            raise tracker.sqlite3.OperationalError("database is locked")
        return real(c, iid, text, **kw)
    monkeypatch.setattr(tracker, "add_log", locked)
    if web:
        assert decisions.handle_answer(row["id"], {"opt": ["1"]})[0] == 200
    else:
        assert phoneanswer.flush(now=T + 11) == 1 and _states(conn) == ["done"]
    err = capfd.readouterr().err
    assert f"#{row['issue_id']}" in err
    assert ("시험을 어디로" in err, HEAD in err) == (web, web)
    assert web or "OperationalError" in err


@pytest.mark.parametrize("state", ["expired", "dropped", "carried"])
def test_closed_without_answer_is_lost(conn, armed, told, resumed, state):
    row = _put(conn)
    _held(conn, row)
    conn.execute("UPDATE issue_decision SET state=? WHERE id=?", (state, row["id"]))
    conn.commit()
    phoneanswer.flush(now=T + 11)
    assert _states(conn) == ["lost"] and len(told) == 1


def test_gone_decision_is_lost(conn, armed, told, resumed):
    row = _put(conn)
    _held(conn, row)
    conn.execute("UPDATE app_answer SET did=999999")
    conn.commit()
    phoneanswer.flush(now=T + 11)
    assert _states(conn) == ["lost"] and [n["title"] for n in told] == ["여기서는 답할 수 없는 결정이다"]


def test_locked_db_retries_once_saved(conn, armed, told, resumed, monkeypatch, capfd):
    row = _put(conn)
    _held(conn, row)
    real, fails = tracker.answer_decision, [1]

    def locked(*a, **kw):
        if fails:
            fails.pop()
            raise tracker.sqlite3.OperationalError("database is locked")
        return real(*a, **kw)
    monkeypatch.setattr(tracker, "answer_decision", locked)
    armed.clear()
    assert phoneanswer.flush(now=T + 11) == 0
    assert _states(conn) == ["give"] and armed == [T + 12]
    assert tracker.get_decision(conn, row["id"])["state"] == "open"
    assert _undo(conn, row) == (409, {"error": "late"})            # 넘기다 멈춘 답은 되돌리지 못한다
    assert phoneanswer.flush(now=T + 12) == 1
    assert _states(conn) == ["done"] and len(_decision_logs(conn, row["issue_id"])) == 1 and len(resumed) == 1 and told == []
    err = capfd.readouterr().err
    assert "시험을 어디로" not in err and HEAD not in err


def test_really_locked_db_keeps_the_hold(conn, armed, told, resumed, monkeypatch):
    row = _put(conn)
    _held(conn, row)
    monkeypatch.setattr(tracker, "BUSY_TIMEOUT_SEC", 0.05)
    armed.clear()
    conn.execute("BEGIN IMMEDIATE")
    try:
        assert phoneanswer.flush(now=T + 11) == 0
    finally:
        conn.rollback()
    assert _states(conn) == ["hold"] and armed == [T + 12]
    assert phoneanswer.flush(now=T + 12) == 1 and _states(conn) == ["done"]


def test_one_failure_does_not_stop_the_next(conn, armed, told, resumed, monkeypatch):
    a, b = _put(conn), _put(conn)
    _held(conn, a)
    _held(conn, b, once=ONCE2)
    real = decisions.handle_answer

    def broken(did, *x, **kw):
        if did == a["id"]:
            raise ValueError("시험을 어디로")
        return real(did, *x, **kw)
    monkeypatch.setattr(decisions, "handle_answer", broken)
    armed.clear()
    assert phoneanswer.flush(now=T + 11) == 1
    assert _states(conn) == ["give", "done"] and armed == [T + 11 + phoneanswer.OOPS_SEC]


def test_crash_between_save_and_mark(conn, armed, told, resumed, monkeypatch):
    row = _put(conn)
    _held(conn, row)
    real = phoneanswer._end
    monkeypatch.setattr(phoneanswer, "_end", lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        phoneanswer.flush(now=T + 11)
    assert _states(conn) == ["give"] and tracker.get_decision(conn, row["id"])["state"] == "answered"
    monkeypatch.setattr(phoneanswer, "_end", real)
    phoneanswer.flush(now=T + 5000)                                # 한 시간 넘게 꺼져 있었어도 이미 들어간 답이다
    assert _states(conn) == ["done"] and told == []
    assert len(_decision_logs(conn, row["issue_id"])) == 1 and len(resumed) == 1


def test_saved_then_reopened_is_not_saved_again(conn, armed, told, resumed):
    """저장하고 표시를 못 한 사이 사람이 그 답을 되돌렸다 — 다시 넣으면 되돌린 답이 살아난다."""
    row = _put(conn)
    _held(conn, row)
    assert phoneanswer.flush(now=T + 11) == 1
    _set_state(conn, "give")
    assert tracker.reopen_decision(conn, row["id"])
    assert phoneanswer.flush(now=T + 12) == 0
    assert _states(conn) == ["done"] and tracker.get_decision(conn, row["id"])["state"] == "open" and told == []


def test_crash_before_save_is_given_again(conn, armed, told, resumed):
    row = _put(conn)
    _held(conn, row)
    _set_state(conn, "give")
    assert phoneanswer.flush(now=T + 11) == 1 and _states(conn) == ["done"]


@pytest.mark.parametrize("state", ["hold", "give"])
def test_older_than_hour_is_lost(conn, armed, told, resumed, state):
    row = _put(conn)
    _held(conn, row)
    _set_state(conn, state)
    assert phoneanswer.flush(now=T + 10 + 3600) == 0
    assert _states(conn) == ["lost"] and tracker.get_decision(conn, row["id"])["state"] == "open"
    assert [n["title"] for n in told] == ["답이 너무 늦게 닿아 넣지 않았다"]
    _held(conn, row, once=ONCE2, now=T + 3700)                     # 색인이 풀려 다시 답할 수 있다


def test_told_outside_the_lock_and_failure_is_swallowed(conn, armed, resumed, monkeypatch, capfd):
    row = _put(conn)
    _held(conn, row)
    _answer_elsewhere(conn, row)
    seen = []

    def tell(phone_id, **kw):
        seen.append((phoneanswer._lock.locked(), _states(conn)))
        raise RuntimeError(kw["body"])
    monkeypatch.setattr(apppush, "tell", tell)
    assert phoneanswer.flush(now=T + 11) == 0
    assert seen == [(False, ["lost"])]
    err = capfd.readouterr().err
    assert "RuntimeError" in err and "타워에만" not in err


def test_flush_from_two_threads_saves_once(conn, armed, told, resumed):
    for i in range(8):
        row = _put(conn)
        _held(conn, row, once=f"two-{i:05d}")
        assert sorted(_race(*[lambda c: phoneanswer.flush(now=T + 11)] * 3)) == [0, 0, 1]
        assert len(_decision_logs(conn, row["issue_id"])) == 1
    assert len(resumed) == 8 and told == []


def _overdue(conn, row):
    tracker.mark_decision_notified(conn, row["id"], at=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(T - 61 * 60)))


def test_default_timer_skips_waiting(conn, armed, told, resumed):
    row = _put(conn)
    _overdue(conn, row)
    _held(conn, row, 2)
    assert batch.apply_decision_defaults() == 0
    assert tracker.get_decision(conn, row["id"])["state"] == "open"
    assert phoneanswer.flush(now=T + 11) == 1
    got = tracker.get_decision(conn, row["id"])
    assert (got["answer_opt"], got["answered_by"]) == (2, "user")


def test_default_timer_still_confirms_the_rest(conn, armed, resumed):
    row, undone = _put(conn), _put(conn)
    _overdue(conn, row)
    _overdue(conn, undone)
    _held(conn, undone)
    _undo(conn, undone)
    assert batch.apply_decision_defaults() == 2


def _slip(did):
    """다른 연결이 지금 폰의 답을 끼워 넣어 본다 → 막힌 까닭, 들어갔으면 빈 글."""
    other = tracker.sqlite3.connect(tracker.DB_PATH, timeout=0)
    try:
        other.execute("INSERT INTO app_answer(did, phone_id, once, state, created) VALUES(?,1,'slip-0001','hold','')", (did,))
        return ""
    except tracker.sqlite3.OperationalError as e:
        return str(e)
    finally:
        other.close()


def test_hold_cannot_slip_in_before_the_default_is_written(conn, armed, resumed, monkeypatch):
    """건너뛸지 잰 뒤와 확정을 쓰기 사이에 폰의 답이 끼지 못한다 — 재는 것과 쓰는 것이 한 쓰기 트랜잭션이다."""
    row = _put(conn)
    _overdue(conn, row)
    real, got = decisions.confirm_default, []

    def confirm(c, r, **kw):
        got.append(_slip(r["id"]))
        return real(c, r, **kw)
    monkeypatch.setattr(decisions, "confirm_default", confirm)
    assert batch.apply_decision_defaults() == 1 and got == ["database is locked"]


def _closed(conn, notified):
    """닫힌 이슈에 기한이 지난 채 남은 결정 — 알림이 간 것과 안 간 것."""
    row = _put(conn)
    _overdue(conn, row)
    if not notified:
        conn.execute("UPDATE issue_decision SET created=notified_at, notified_at=NULL WHERE id=?", (row["id"],))
        conn.commit()
    tracker.update(conn, row["issue_id"], state="done")
    return row


@pytest.mark.parametrize("notified", [True, False])
def test_closed_issue_sweep_skips_waiting(conn, armed, told, resumed, notified):
    row = _closed(conn, notified)
    _held(conn, row, 2)
    assert batch.settle_closed_issue_decisions() == (0, 0)
    assert tracker.get_decision(conn, row["id"])["state"] == "open"
    _undo(conn, row)
    assert batch.settle_closed_issue_decisions() == ((1, 0) if notified else (0, 1))


@pytest.mark.parametrize("notified", [True, False])
def test_hold_cannot_slip_in_before_the_sweep_writes(conn, armed, resumed, monkeypatch, notified):
    """닫힌 이슈의 확정과 만료도 재는 것과 쓰는 것이 한 쓰기 트랜잭션이다."""
    row = _closed(conn, notified)
    got = []
    monkeypatch.setattr(decisions, "confirm_default", lambda *a, **kw: False)       # 확정할 답이 없는 결정처럼 만료로 간다
    real = tracker.set_decision_state

    def expire(c, did, state, **kw):
        got.append(_slip(did))
        return real(c, did, state, **kw)
    monkeypatch.setattr(tracker, "set_decision_state", expire)
    assert batch.settle_closed_issue_decisions() == (0, 1) and got == ["database is locked"]


# ── 대기 일과 타이머 ──────────────────────────────────────────────────────────

def test_hold_leaves_a_job(conn, armed, told, resumed):
    row = _put(conn)
    _held(conn, row)
    job = _jobs(conn)[0]
    assert json.loads(job["payload"]) == {"id": _rows(conn)[0]["id"]}
    assert (job["executor_id"], job["state"], job["priority"]) == (work.LOCAL_EXECUTOR, "queued", 0)
    at = time.mktime(time.strptime(job["not_before"], "%Y-%m-%dT%H:%M:%S"))
    assert T + 10 <= at < T + 11                                   # 초로 자르며 때보다 이르게 서지 않는다
    assert _hold(conn, row, once=ONCE2, now=T)[0] == 409 and len(_jobs(conn)) == 1        # 진 누름은 일도 안 남긴다


def test_job_has_a_handler():
    assert phoneanswer.KIND in work.KINDS and work._HANDLERS[phoneanswer.KIND]


def test_job_alone_delivers(conn, armed, told, resumed, monkeypatch):
    """타이머 없이(콘솔이 다시 떴다) 대기 일 하나로 넘어간다."""
    row = _put(conn)
    _held(conn, row, now=T - 20)
    assert work.run_queued(conn) == [_jobs(conn)[0]["id"]]
    assert _states(conn) == ["done"] and _jobs(conn)[0]["state"] == "done"
    assert tracker.get_decision(conn, row["id"])["state"] == "answered"


def test_job_waits_while_locked(conn, armed, told, resumed, monkeypatch):
    row = _put(conn)
    _held(conn, row, now=T - 20)
    rid = _rows(conn)[0]["id"]

    def locked(*a, **kw):
        raise tracker.sqlite3.OperationalError("database is locked")
    with monkeypatch.context() as m:
        m.setattr(tracker, "answer_decision", locked)
        assert phoneanswer.run_job({"id": rid})[1:] == ("held", {"retry_sec": phoneanswer.AGAIN_SEC})
    assert phoneanswer.run_job({"id": rid})[1] == "done" and _states(conn) == ["done"]
    assert phoneanswer.run_job({"id": rid})[1] == "done" and len(resumed) == 1             # 이미 끝난 답
    assert phoneanswer.run_job({"id": 999})[1] == "done"


def test_job_does_not_wait_for_the_timer(conn, armed, told, resumed):
    """타이머가 넘기는 중이면(세션을 띄우느라 오래 걸릴 수 있다) 대기 일 고리를 붙들지 않고 1초 뒤로 미룬다."""
    row = _put(conn)
    _held(conn, row, now=T - 20)
    rid, out = _rows(conn)[0]["id"], []
    armed.clear()
    with phoneanswer._lock:
        th = threading.Thread(target=lambda: out.append(phoneanswer.run_job({"id": rid})), daemon=True)
        th.start()
        th.join(20)
        assert out and out[0][1:] == ("held", {"retry_sec": phoneanswer.AGAIN_SEC})
    assert _states(conn) == ["hold"] and armed == []               # 다음 때는 넘기는 쪽이 건다
    assert phoneanswer.run_job({"id": rid})[1] == "done" and _states(conn) == ["done"]


def test_job_when_the_db_does_not_open(conn, monkeypatch):
    def broken():
        raise tracker.sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "connect", broken)
    assert phoneanswer.run_job({"id": 1})[1] == "held"


def test_boot_arms_leftover(conn, told, resumed, _no_phone_answer_thread):
    got = _no_phone_answer_thread
    assert phoneanswer.boot(conn) == 0 and got == [] and phoneanswer._alarm is None
    a, b = _put(conn), _put(conn)
    _held(conn, a, now=T + 5)
    _held(conn, b, once=ONCE2)
    got.clear()
    phoneanswer._alarm, phoneanswer._on = None, False              # 새로 뜬 콘솔
    assert phoneanswer.boot(conn) == 2 and phoneanswer._alarm == T + 10
    assert got == [phoneanswer._loop]


def test_arm_keeps_the_earliest(conn, _no_phone_answer_thread):
    phoneanswer.arm(T + 20)
    phoneanswer.arm(T + 10)
    phoneanswer.arm(T + 30)
    assert phoneanswer._alarm == T + 10 and len(_no_phone_answer_thread) == 1
    assert phoneanswer._nap(T + 4) == 6 and phoneanswer._nap(T + 11) == 0 and phoneanswer._nap(T - 100) == phoneanswer.NAP_SEC


def test_loop_flushes_and_survives_a_failure(conn, monkeypatch):
    class Stop(BaseException):
        pass
    calls = []

    def flush():
        calls.append(phoneanswer._alarm)
        if len(calls) == 1:
            raise RuntimeError("깨짐")
        raise Stop
    monkeypatch.setattr(phoneanswer, "flush", flush)
    monkeypatch.setattr(phoneanswer, "OOPS_SEC", 0)
    phoneanswer.arm(time.time() - 1)
    with pytest.raises(Stop):
        phoneanswer._loop()
    assert calls == [None, None] and phoneanswer._on is False


def test_console_boots_the_timer(conn, armed, monkeypatch):
    import console
    _held(conn, _put(conn))
    armed.clear()
    assert console._phone_answer_start() == 1 and armed == [T + 10]
    monkeypatch.setattr(phoneanswer, "boot", lambda conn: 1 / 0)
    assert console._phone_answer_start() is None                   # 실패해도 콘솔은 뜬다
