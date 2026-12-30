"""#20794 Task 7 — 접힌 승인 카드: 승인 물음만 서고 갈림길은 「세션이 정한 것 N」 한 줄로 접힌다(설계 4.2·7, 시안 2절 B)."""
import html
import json
import re
import subprocess

import pytest

import decision_panel
import decisions
import defaults
import issues
import settle
import settled_page
import tracker
import ui
from helpers import new_issue
from test_deccard_js import _HARNESS, _node as _run

ASK = "1) 승인: 이대로 승인 — 만들기 시작한다 (권장, 갈림길을 모두 담았다) / 고칠 곳을 적는다 — 적은 대로 고쳐 다시 묻는다"
F2 = "달 이름 자리: 왼쪽에 붙인다 — 넘기는 동안 보인다 (권장, 늘 보인다) / 위에 띄운다 — 사진이 넓어진다"
F3 = "사진 차례: 새것부터 — 방금 올린 것이 먼저 선다 (권장) / 옛것부터 — 앨범처럼 넘긴다"
F4 = "묶는 단위: 날마다 — 하루가 한 묶음이다 / 달마다 — 한 달이 한 묶음이다 (권장, 넘기는 수가 준다)"
SEE = "볼 것: 시안 /docs — 볼 것 2: 자리 그림 /docs/a"


def _text(*forks, ask=ASK, note="없음 — 기다린다", title="사진첩 설계와 합격선 승인"):
    qs = " · ".join([ask, *(f"{n}) {f}" for n, f in enumerate(forks, 2))])
    return f"[결정 필요] {title} — 목적: 옛 사진을 빨리 찾게 한다 — 달마다 묶으면 덜 넘긴다 — {SEE} — {qs} · 기본값(답 없으면): {note}"


def _post(conn, *forks, iid=None, **kw):
    iid = iid or new_issue(conn, "사진첩")
    tracker.set_src("web", "")
    code, _b, _l = issues.handle_log(iid, {"text": [_text(*(forks or (F2, F3, F4)), **kw)]})
    assert code == 200
    return tracker.decisions(conn, iid)[-1]


def _rows(conn, did):
    return [(r["q"], r["kind"], r["rec"], r["mode"], r["pick"], bool(r["seen_at"])) for r in
            conn.execute("SELECT * FROM settled WHERE did=? ORDER BY q", (did,))]


def _folded(conn, row):
    return decisions.decision_model(row, conn)["folded"]


def _off(conn):
    defaults.put(conn, "settle.fork", "0")
    conn.commit()


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(issues, "_notify_new_decision", lambda *a: None)
    tracker.set_src("web", "")
    yield
    tracker.clear_src()


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


# ── 무엇을 접나 ─────────────────────────────────────────────────────────

def test_only_the_forks_fold(conn):
    row = _post(conn)
    assert _folded(conn, row) == [2, 3, 4] == settle.foldable(conn, row, decisions.decision_model(row))
    assert decisions.decision_model(row)["folded"] == [2, 3, 4]        # 그리는 쪽은 커넥션이 없다


@pytest.mark.parametrize("name", ["이번 합격선", "이름 규칙", "예외 처리", "정하는 원칙"])
def test_a_boundary_name_stays_open(conn, name):
    assert _folded(conn, _post(conn, F2, f"{name}: 넓게 잡는다 — 한 번에 닫는다 (권장) / 좁게 잡는다 — 나눠 닫는다")) == [2]


@pytest.mark.parametrize("fork", [
    "운영 PC 이름: 그대로 둔다 — 손이 안 간다 (권장) / 바꾼다 — 짧아진다",
    "옛 사진: 그대로 둔다 — 자리를 먹는다 (권장) / 삭제한다 — 자리가 빈다",
    "넣을 곳: DB 에 넣는다 — 찾기 쉽다 (권장) / 파일에 넣는다 — 옮기기 쉽다",
])
def test_a_risk_word_in_the_name_or_an_option_stays_open(conn, fork):
    assert _folded(conn, _post(conn, F2, fork)) == [2]


def test_a_fork_without_one_recommendation_stays_open(conn):
    assert _folded(conn, _post(conn, F2, "순서: 앞 — 먼저 / 뒤 — 나중")) == [2]


def test_boundary_words_in_the_card_title_do_not_matter(conn):
    assert _folded(conn, _post(conn, F2, title="합격선 승인")) == [2]


@pytest.mark.parametrize("ask,yes", [
    ("1) 합격선: 이대로 승인 — 기록한다 (권장) / 고칠 곳을 적는다 — 다시 묻는다", True),
    ("1) 승인: 이 시안으로 착수한다 — 만든다 (권장) / 고칠 곳을 적는다 — 다시 묻는다", True),
    ("1) 승인 권한: 주인만 — 한 사람이 누른다 (권장) / 팀 누구나 — 빨리 풀린다", False),
    ("1) 때: 승인 뒤에 — 늦다 (권장) / 바로 — 빠르다", False),
])
def test_what_counts_as_an_approval(conn, ask, yes):
    row = _post(conn, F2, ask=ask)
    assert _folded(conn, row) == ([2] if yes else [])
    assert bool(_rows(conn, row["id"])) is yes


SIGN = "{n}) 화면 시안: 시안대로 — 그대로 만든다 (권장) / {fix} — 고쳐 다시 보인다"


@pytest.mark.parametrize("fix", ["고칠 곳을 적는다", "고칠 점을 적는다", "고칠 것을 적겠다", "고칠 값을 적는다", "고칠 꼴을 답에 적는다", "고칠 곳을 적어 보낸다", "되돌릴 곳을 적는다",
                                 "고칠 문장을 적는다", "고칠 것이 있으면 적는다", "고칠 곳이 있으면 글로 적어 보낸다",
                                 "고칠 것 있으면 적는다", "고칠 것이 있다면 적는다", "고칠 곳만 적는다",
                                 "고칠 문구만 알려 준다", "고칠 문장만 적는다", "수정할 사항만 알려 준다", "고칠 게 있으면 적는다", "고칠 사항 있으면 적는다"])
def test_a_second_sign_off_is_neither_folded_nor_recorded(conn, fix):
    """「이대로 확정」·「시안대로」 옆에 고칠 것을 적는 보기가 있으면 세션이 정한 갈림길이 아니라 승인 물음이다."""
    row = _post(conn, F2, SIGN.format(n=3, fix=fix)[3:])
    assert _folded(conn, row) == [2] == [r[0] for r in _rows(conn, row["id"])]
    assert re.search(r'data-asks="b0:0:1 b2:0:1"', _detail(row))


@pytest.mark.parametrize("ask", ["1) 합격선: 이대로 확정 — 기록한다 (권장) / 고칠 곳을 적는다 — 다시 묻는다", SIGN.format(n=1, fix="고칠 점을 적는다")])
def test_a_free_approve_wording_still_makes_an_approval_card(conn, ask):
    assert _folded(conn, _post(conn, F2, ask=ask)) == [2]


@pytest.mark.parametrize("opt", ["고칠 곳을 적는 칸을 둔다", "고칠 곳을 목록에 적는다", "고친 값을 적는다", "고칠 점을 적지 않는다", "고칠 것만 보인다",
                                 "고칠 곳에 적는다", "고칠 것이 있으면 목록에 적는다", "고칠 것이 있으면 적는 칸을 둔다",
                                 "바꿀 칸만 적는다", "수정할 파일만 적는다", "뺄 이름만 알려 준다"])
def test_a_plain_fork_about_fixes_is_still_a_fork(conn, opt):
    fork = f"검사 결과: {opt} — 나중에 찾는다 (권장) / 수만 보인다 — 짧다"
    row = _post(conn, F2, fork)
    assert _folded(conn, row) == [2, 3] == [r[0] for r in _rows(conn, row["id"])]
    assert _folded(conn, _post(conn, F2, ask=f"1) {fork}")) == []


def test_off_or_answered_folds_nothing(conn):
    row = _post(conn)
    _off(conn)
    assert _folded(conn, row) == [] == decisions.decision_model(row)["folded"]
    defaults.put(conn, "settle.fork", "1")
    conn.commit()
    decisions.handle_answer(row["id"], {"b0": ["0"], "b1": ["0"], "b2": ["0"], "b3": ["1"]})
    assert _folded(conn, tracker.get_decision(conn, row["id"])) == []


# ── 기록 ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("on", [True, False])
def test_posting_records_every_fork_as_asked(conn, on):
    if not on:
        _off(conn)
    row = _post(conn, F2, F4, "이름 규칙: 짧게 — 읽기 쉽다 (권장) / 길게 — 뜻이 선다")
    assert _rows(conn, row["id"]) == [(2, "fork", 1, "asked", None, False), (3, "fork", 2, "asked", None, False),
                                      (4, "fork", 1, "asked", None, False)]


def test_a_failed_record_keeps_the_card(conn, monkeypatch, capsys):
    import sqlite3

    def boom(*_a, **_k):
        raise sqlite3.OperationalError("locked")
    monkeypatch.setattr(settle, "record", boom)
    row = _post(conn)
    assert row["state"] == "open" and "갈림길 기록 실패" in capsys.readouterr().err


def test_approving_as_is_settles_the_folded_forks(conn):
    row = _post(conn)
    assert decisions.handle_answer(row["id"], {"b0": ["0"], "b1": ["0"], "b2": ["0"], "b3": ["1"]})[0] == 200
    assert _rows(conn, row["id"]) == [(2, "fork", 1, "settled", 1, True), (3, "fork", 1, "settled", 1, True), (4, "fork", 2, "settled", 2, True)]
    assert settle.rates(conn, "fork") == {"asked": (0, 0), "flipped": (0, 3)}
    text = tracker.get_decision(conn, row["id"])["answer"]
    assert "1) 승인: 이대로 승인" in text and "4) 묶는 단위: 달마다" in text


def test_a_changed_fold_is_a_flip_and_an_open_question_is_not_settled(conn):
    row = _post(conn, F2, F3, "이름 규칙: 짧게 — 읽기 쉽다 (권장) / 길게 — 뜻이 선다")
    decisions.handle_answer(row["id"], {"b0": ["0"], "b1": ["1"], "b2": ["0"], "b3": ["1"]})
    assert _rows(conn, row["id"]) == [(2, "fork", 1, "settled", 2, True), (3, "fork", 1, "settled", 1, True), (4, "fork", 1, "asked", 2, False)]
    assert settle.rates(conn, "fork") == {"asked": (0, 1), "flipped": (1, 2)}


FIX = {"b0": ["1"], "note": ["달 이름을 더 크게"]}


def test_a_fix_answer_does_not_agree_to_the_folds(conn):
    """「고칠 곳」으로 돌려보낸 카드 — 손대지 않은 갈림길은 어느 비율에도 저녁 한 장에도 안 들고, 바꾼 것만 뒤집힘이다."""
    row = _post(conn, F2, F3, F4, "이름 규칙: 짧게 — 읽기 쉽다 (권장) / 길게 — 뜻이 선다")
    decisions.handle_answer(row["id"], {**FIX, "b1": ["1"], "b2": ["0"], "b3": ["1"], "b4": ["0"]})
    assert _rows(conn, row["id"]) == [(2, "fork", 1, "settled", 2, True), (3, "fork", 1, "settled", 0, True), (4, "fork", 2, "settled", 0, True),
                                      (5, "fork", 1, "asked", 1, False)]
    assert settle.rates(conn, "fork") == {"asked": (1, 1), "flipped": (1, 1)}
    conn.execute("UPDATE issue_decision SET answered_at='2026-12-29T14:00:00' WHERE id=?", (row["id"],))
    conn.commit()
    assert settled_page.groups(conn, "2026-12-29", None, now="2026-12-29T19:00:00")["small"] == []


def test_a_fix_on_the_second_sign_off_counts_too(conn):
    row = _post(conn, F2, SIGN.format(n=3, fix="고칠 점을 적는다")[3:])
    decisions.handle_answer(row["id"], {"b0": ["0"], "b1": ["0"], "b2": ["1"], "note": ["더 크게"]})
    assert _rows(conn, row["id"]) == [(2, "fork", 1, "settled", 0, True)]


def test_fix_answers_do_not_dilute_the_brake(conn):
    for _ in range(2):
        decisions.handle_answer(_post(conn)["id"], {**FIX, "b1": ["0"], "b2": ["0"], "b3": ["1"]})
    for _ in range(2):
        assert defaults.get(conn, "settle.fork")
        decisions.handle_answer(_post(conn)["id"], {"b0": ["0"], "b1": ["1"], "b2": ["1"], "b3": ["0"]})
    assert "6건 가운데 6건" in settle.off_why(conn, "fork")["text"]


@pytest.mark.parametrize("path", ["bulk", "many"])
def test_the_brake_waits_for_the_whole_request(conn, path):
    """한 요청으로 카드 셋에 답한다 — 가운데서 종류가 꺼져도 뒤 카드의 갈림길은 접혔던 것이다."""
    defaults.put(conn, "settle.brake_pct", "10")
    iid = new_issue(conn, "사진첩")
    for _ in range(2):
        settle.record(conn, 900 + _, iid, "fork", 1, "settled")
        settle.note_answer(conn, 900 + _, {0: 2})
        settle.mark_seen(conn, [900 + _])
    dids = [_post(conn, iid=iid)["id"] for _ in range(3)]
    if path == "bulk":
        code, obj, _ = decisions.handle_accept_proposals(iid, {"d": [f"{d}:b" for d in dids]})
    else:
        code, obj, _ = decisions.handle_answers(iid, {"d": list(map(str, dids)), **{f"d{d}_b{i}": [v] for d in dids for i, v in enumerate("0001")}})
    assert code == 200 and obj["ok"] == dids
    assert {r[3] for d in dids for r in _rows(conn, d)} == {"settled"}
    assert "11건 가운데 2건" in settle.off_why(conn, "fork")["text"]


@pytest.mark.parametrize("path", ["bulk", "many"])
def test_the_bulk_paths_settle_too(conn, path):
    row = _post(conn)
    did = row["id"]
    if path == "bulk":
        code, obj, _ = decisions.handle_accept_proposals(row["issue_id"], {"d": [f"{did}:b"]})
    else:
        code, obj, _ = decisions.handle_answers(row["issue_id"], {"d": [str(did)], **{f"d{did}_b{i}": [v] for i, v in enumerate("0001")}})
    assert code == 200 and obj["ok"] == [did]
    assert [r[3:5] for r in _rows(conn, did)] == [("settled", 1), ("settled", 1), ("settled", 2)]


def test_a_whole_card_text_answer_counts_for_neither(conn):
    row = _post(conn)
    decisions.handle_answer(row["id"], {"text": ["화면을 다시 그린다"]})
    assert [r[4] for r in _rows(conn, row["id"])] == [0, 0, 0]
    assert settle.rates(conn, "fork") == {"asked": (0, 0), "flipped": (0, 0)}


def test_session_and_timeout_answers_fill_nothing(conn):
    row = _post(conn)
    tracker.set_src("cli", "")
    decisions.handle_answer(row["id"], {"b0": ["0"], "b1": ["1"], "b2": ["0"], "b3": ["1"]})
    assert {r[3:5] for r in _rows(conn, row["id"])} == {("asked", None)}


def test_off_leaves_the_forks_asked(conn):
    _off(conn)
    row = _post(conn)
    decisions.handle_answer(row["id"], {"b0": ["0"], "b1": ["1"], "b2": ["0"], "b3": ["1"]})
    assert [r[3:] for r in _rows(conn, row["id"])] == [("asked", 2, False), ("asked", 1, False), ("asked", 2, False)]


def test_the_server_decides_what_was_folded_when_answered(conn):
    """화면이 접힌 채 그려진 뒤 종류를 껐으면 펴 있던 것으로 친다 — 폼에 실린 말은 안 본다."""
    row = _post(conn)
    _off(conn)
    decisions.handle_answer(row["id"], {"b0": ["0"], "b1": ["0"], "b2": ["0"], "b3": ["1"], "folded": ["2", "3", "4"]})
    assert {r[3] for r in _rows(conn, row["id"])} == {"asked"}


def test_enough_flipped_folds_turn_the_kind_off(conn):
    for _ in range(2):
        row = _post(conn)
        decisions.handle_answer(row["id"], {"b0": ["0"], "b1": ["1"], "b2": ["1"], "b3": ["0"]})
    assert not defaults.get(conn, "settle.fork") and "6건 가운데 6건" in settle.off_why(conn, "fork")["text"]


def test_an_approved_card_shows_in_the_evening_sheet(conn):
    """승인하며 바꾼 갈림길은 사람이 정한 것이라 안 선다(`settled_page.groups`)."""
    row = _post(conn)
    decisions.handle_answer(row["id"], {"b0": ["0"], "b1": ["1"], "b2": ["0"], "b3": ["1"]})
    conn.execute("UPDATE issue_decision SET answered_at='2026-12-29T14:00:00' WHERE id=?", (row["id"],))
    conn.commit()
    small = settled_page.groups(conn, "2026-12-29", None, now="2026-12-29T19:00:00")["small"]
    assert sorted(r["q"] for r in small) == [3, 4]


# ── 세 자리의 그림 ──────────────────────────────────────────────────────

def _detail(row):
    return decisions.decision_area("t", row["issue_id"], [row], on=False)


def _panel(row):
    return decision_panel.render("t", {"id": row["issue_id"], "title": "사진첩"}, [row], prior={})


def _talk(row):
    return decision_panel.talk_card("t", {"id": row["issue_id"], "title": "사진첩"}, [row])


PLACES = pytest.mark.parametrize("draw", [_detail, _panel, _talk], ids=["detail", "panel", "talk"])


def _fold(h):
    got = re.search(r'<details class="forkfold".*?</div></details>', h, re.S)
    return got and got[0]


def _lines(fold):
    return [html.unescape(re.sub(r"<[^>]+>", "", x)) for x in re.findall(r'<span class="sf-l"[^>]*>(.*?</span>)</span>', fold)]


@PLACES
def test_the_line_names_each_fork_and_its_pick_while_shut(conn, draw):
    h = draw(_post(conn))
    fold = _fold(h)
    assert h.count("data-sfold") == 1 and " open" not in fold[:fold.index(">")]
    summary = fold[:fold.index("</summary>")]
    assert _lines(summary) == ["달 이름 자리 — 왼쪽에 붙인다", "사진 차례 — 새것부터", "묶는 단위 — 달마다"]
    assert re.sub(r"<[^>]+>", "", summary).startswith("세션이 정한 것 3") and 'class="sf-c" hidden' in summary
    assert "이대로 승인" not in fold and "이대로 승인" in h.replace(fold, "")


@PLACES
def test_shut_radios_are_checked_so_the_form_carries_them(conn, draw):
    fold = _fold(draw(_post(conn)))
    on = re.findall(r'<input type="radio" name="(?:d\d+_)?(b\d)" value="(\d)"[^>]* checked', fold)
    assert on == [("b1", "0"), ("b2", "0"), ("b3", "1")]
    assert fold.count("세션이 정함") == 3 and ">제안<" not in fold


@PLACES
def test_a_fork_keeps_its_own_link_inside_the_fold(conn, draw):
    h = draw(_post(conn))
    fold = _fold(h)
    assert "자리 그림" in fold and h.count("<span>자리 그림</span>") == 1 and "<span>시안</span>" not in fold


@PLACES
def test_an_unfolded_question_stays_with_the_approval(conn, draw):
    h = draw(_post(conn, F2, "이름 규칙: 짧게 — 읽기 쉽다 (권장) / 길게 — 뜻이 선다"))
    fold = _fold(h)
    assert "이름 규칙" not in fold and "이름 규칙" in h and _lines(fold) == ["달 이름 자리 — 왼쪽에 붙인다"]


def test_the_send_button_says_what_goes(conn):
    row = _post(conn)
    assert re.search(r'<button type="submit" class="btn sm" data-sf-go>승인 보내기</button>', _detail(row))
    assert "이 조합으로 답" not in _detail(row) and "다르게 고르기" not in _detail(row)
    m = decisions.decision_model(row)
    assert [decisions.fold_send(m, s) for s in ([0, 0, 0, 1], [1, 0, 0, 1], [-1, 0, 0, 1])] == ["승인 보내기", "고칠 곳 보내기", decisions.APPROVE_WAIT]
    # 미리 고르는 것은 기본값뿐이다(이슈 #20056 판단 8) — 권장뿐인 승인은 사람이 고른다
    assert decision_panel.go_label([decision_panel.model(row, pre=True)]) == (decisions.APPROVE_WAIT, True)
    dflt = _post(conn, F2, note="1) 이대로 승인 2) 왼쪽에 붙인다")
    assert decision_panel.go_label([decision_panel.model(dflt, pre=True)]) == ("승인 보내기", False)


@PLACES
def test_the_approval_marks_ride_on_the_card(conn, draw):
    assert draw(_post(conn)).count('data-asks="b0:0:1"') == 1


@PLACES
def test_off_or_no_approval_draws_the_card_of_today(conn, draw, monkeypatch):
    """끄면 지금 카드 그대로다(시안 B4) — 접을 것이 없다고 답하는 관제소의 그림과 같고, 접기의 글과 표식이 하나도 없다."""
    plain = _post(conn, F2, F3, ask="1) 승인 권한: 주인만 — 한 사람이 누른다 (권장) / 팀 누구나 — 빨리 풀린다")
    row = _post(conn)
    with monkeypatch.context() as m:
        m.setattr(settle, "foldable", lambda *_a: [])
        want = draw(row)
    _off(conn)
    for h in (draw(row), draw(plain)):
        assert not any(w in h for w in ("forkfold", "data-sfold", "data-asks", "sf-", "data-said", "세션이 정"))
    assert draw(row) == want


def test_the_fold_does_not_borrow_the_talk_seams_class(conn):
    """대화 면의 접힌 이음매가 `.seam.sfold` 다(`talkview`) — 같은 이름이면 카드의 위 선이 그 줄에도 선다."""
    assert 'class="sfold' not in _talk(_post(conn)) and "\n.sfold" not in ui.CSS


# ── 화면 스크립트와 같은 글 ───────────────────────────────────────────────

def _node(js):
    got = subprocess.run(["node", "-e", "global.window={};global.document={addEventListener(){}};\n" + ui._web("decsend.js") + "\n" + js],
                         capture_output=True, text=True, timeout=60)
    assert got.returncode == 0, got.stderr
    return json.loads(got.stdout)


def test_the_script_names_the_send_button_like_the_server(conn):
    row = _post(conn)
    m = decisions.decision_model(row)
    asks = re.search(r'data-asks="([^"]+)"', decisions.fold_asks(m))[1]
    got = _node(f"const X=window.esqDecSend;console.log(JSON.stringify([{{b0:'0'}},{{b0:'1'}},{{}}].map(f=>X.foldGo({asks!r},f))))")
    assert got == [decisions.fold_send(m, s) for s in ([0], [1], [-1])]
    assert _node("const X=window.esqDecSend;console.log(JSON.stringify([X.foldSay(0),X.foldSay(2)]))") == [decisions.FOLD_KEEP, "바꾼 2건도 함께 간다"]


def test_an_empty_fix_is_locked_like_the_single_approval_card(conn):
    """「고칠 곳을 적는다」는 글도 파일도 없으면 아직 고르는 중이다(이슈 #20611) — 대화 카드와 결정 판이 같은 이름으로 잠근다."""
    m = {"did": "7", "kind": "bundle", "sug": "0,0", "sq": "", "nq": 2, "asks": "b0:0:1", "sets": {"b1": "0"}, "touched": True}
    en = [["d7_b0", "1"], ["d7_b1", "0"]]
    card = """(function(e, o){ var s = C.pick(M, e, o), mode = C.modeOf(s, {chosen: '', touched: true});
      return [C.goLabel(s, {draft: !!(s.text || s.imgs), mode: mode}), C.complete(s), C.hintOf(s), C.sendText(s, {heads: ['고칠 곳을 적는다']}), window.esqDecSend.fills(M, s)]; })"""
    got = _run(_HARNESS + str(ui.DECSEND_JS) + str(ui.DECCARD_JS) + str(ui.DECPANEL_JS) + f"\nconst C=window.esqDecCard,P=window.esqDecPanel,M={json.dumps(m)},E={json.dumps(en)},F={card};"
                "const p=(e,x)=>P.label([P.state(Object.assign({},M,x),e)]);"
                "console.log(JSON.stringify([F(E,{}),F(E,{text:true}),F(E,{imgs:1}),p(E),p(E.concat([['d7_note','x']])),p(E,{imgs:1}),F([['d7_b0','0'],E[1]],{})]))")
    lock, text, pic, plock, ptext, ppic, yes = got
    assert lock == [{"t": "고칠 곳을 적는다", "off": True}, False, "고칠 곳", "고칠 곳을 적는다", None]
    assert plock == {"text": "고칠 곳을 적는다", "disabled": True}
    assert text[:2] == pic[:2] == [{"t": "고칠 곳 보내기", "off": False}, True]
    assert ptext == ppic == {"text": "고칠 곳 보내기", "disabled": False}
    assert yes[0] == {"t": "승인 보내기", "off": False}


def test_without_the_script_the_fix_button_is_not_locked(conn):
    assert re.search(r'<button type="submit" class="btn sm" data-sf-go>', _detail(_post(conn, note="1) 고칠 곳을 적는다 2) 왼쪽에 붙인다")))
