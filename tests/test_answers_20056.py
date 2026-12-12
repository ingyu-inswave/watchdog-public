"""결정 여럿을 다 고른 뒤 한 번에 보내기(이슈 #20056) — 제안 규칙(`suggest`)·일괄 끝점 `answers`·여러 건 글.

정본은 `specs/2026-12-07-answer-all-20056-mockups/decisions.md`(판단 번호는 그 표의 번호)다. 결정 글은 모두 지어낸 것이다."""
import datetime
import json
import urllib.parse

import pytest

import batch
import decisions
import issues
import peersock
import tracker

P = tracker.DECISION_PREFIX
WAIT = "기본값(답 없으면): 없음 — 기다린다"

REC = (f"{P} 우산 꽂이 자리 — 현관이 좁다. 비 오는 날만 붐빈다. — "
       "1) 신발장 옆에 둔다 — 문을 열 때 한 걸음 비켜서야 하지만 젖은 우산이 거실로 들어가지 않는다 (권장, 물이 덜 튄다)"
       f" 2) 베란다에 둔다 — 멀다 · {WAIT}")
REC_TWO = f"{P} 화분 물 주는 날 — 1) 월요일 (권장) 2) 목요일 (권장) 3) 일요일 · {WAIT}"
DFLT = f"{P} 달력 색 — 1) 파랑 2) 초록 · 기본값(답 없으면): 2"
DFLT_REC = f"{P} 컵 개수 — 1) 네 개 (권장) 2) 여섯 개 · 기본값(답 없으면): 2"
PLAIN = f"{P} 의자 천 — 1) 무명 2) 가죽 · {WAIT}"
BUND = (f"{P} 소풍 준비 — 1) 탈것: 버스 (권장) / 기차 · 2) 도시락: 김밥 / 샌드위치 (권장, 식어도 된다)"
        f" · 3) 모이는 때: 아홉 시 (권장) / 열 시 · {WAIT}")
BUND_PART = f"{P} 이사 순서 — 1) 짐: 책부터 (권장) / 옷부터 · 2) 차: 작은 차 / 큰 차 · {WAIT}"
BUND_TWO = f"{P} 벽 칠하기 — 1) 색: 흰색 (권장) / 회색 (권장) · 2) 붓: 큰 붓 (권장) / 작은 붓 · {WAIT}"
BUND_DFLT = (f"{P} 책장 정리 — 1) 차례: 크기 / 색 (권장) · 2) 먼지: 닦는다 (권장) / 둔다"
             " · 기본값(답 없으면): 1) 크기 2) 닦는다")
FREE = f"{P} 개 이름 — 글로 적어 준다"


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


@pytest.fixture()
def resumed(monkeypatch):
    got = []
    monkeypatch.setattr(batch, "resume_on_decision", lambda c, iid, **kw: got.append((iid, kw)) or ("waiting", ""))
    return got


def _add(conn, iid, text):
    issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, text), text)
    return tracker.decisions(conn, iid)[-1]["id"]


def _issue(conn, *texts):
    iid = tracker.create(conn, "여러 결정", size="S")
    return iid, [_add(conn, iid, t) for t in texts]


def _m(conn, did):
    return decisions.decision_model(tracker.get_decision(conn, did))


def _logs(conn, iid, head):
    return [e["text"] for e in tracker.logs(conn, iid) if e["text"].startswith(head)]


# --- 제안 규칙(판단 2) --------------------------------------------------------------------

@pytest.mark.parametrize("text,want", [
    (DFLT, {"kind": "opt", "opt": 2, "text": "2) 초록", "short": "2) 초록", "src": "default"}),
    (DFLT_REC, {"kind": "opt", "opt": 2, "text": "2) 여섯 개", "short": "2) 여섯 개", "src": "default"}),
    (REC, {"kind": "opt", "opt": 1, "short": "1) 신발장 옆에 둔다", "src": "rec"}),
    (REC_TWO, None),                                              # 권장이 둘이면 사람이 고른다
    (PLAIN, None),
    (FREE, None),
    (BUND, {"kind": "bundle", "picks": [0, 1, 0], "text": "1) 탈것: 버스 · 2) 도시락: 샌드위치 · 3) 모이는 때: 아홉 시",
            "short": "버스 · 샌드위치 · 아홉 시", "src": "rec"}),
    (BUND_PART, None),                                            # 일부 물음에만 있으면 제안이 없는 결정이다
    (BUND_TWO, None),
    (BUND_DFLT, {"kind": "bundle", "picks": [0, 0], "src": "default"}),
])
def test_suggest_rule(conn, text, want):
    _iid, (did,) = _issue(conn, text)
    s = _m(conn, did)["suggest"]
    if want is None:
        assert s is None
    else:
        assert {k: s[k] for k in want} == want
        assert set(s) == {"kind", "text", "short", "src", "opt" if s["kind"] == "opt" else "picks"}


def test_suggest_keeps_proposal_and_rec(conn):
    """판단 5 — 제안은 새 칸이다. 권장만 있는 결정의 `proposal` 은 여전히 없고, 기본값이 있으면 두 칸의 답이 같다."""
    _iid, dids = _issue(conn, REC, BUND, DFLT, BUND_DFLT)
    ms = [_m(conn, d) for d in dids]
    assert [m["proposal"] for m in ms[:2]] == [None, None] and ms[0]["rec"] == 1
    for m in ms[2:]:
        assert m["suggest"] == dict(m["proposal"], src="default") and "src" not in m["proposal"]


def test_suggest_status_quo_default(conn):
    """문항 2 — 기본값이 현 상태 유지여도 제안이 있는 결정이고, `kind` 는 'opt' 에 그 번호다."""
    iid = tracker.create(conn, "현 상태 유지", size="S")
    did = tracker.add_decision(conn, iid, title="문패", body="", options=["바꾼다"], default_opt=2)
    m = _m(conn, did)
    assert m["sq"] == 2
    assert (m["suggest"]["kind"], m["suggest"]["opt"], m["suggest"]["src"]) == ("opt", 2, "default")


def test_recommendation_only_is_never_auto_answered(conn):
    """판단 5 — 시간이 지나 저절로 답하는 범위는 그대로다. 권장만 있는 결정은 기한이 지나도 열린 채이고, 같은 때 숫자
    기본값이 있는 결정은 닫힌다(막는 쪽만 재면 확정기가 죽어도 초록이다)."""
    _iid, (rec, bund, dflt) = _issue(conn, REC, BUND, DFLT)
    past = datetime.datetime.now() - datetime.timedelta(minutes=batch.DECISION_AUTO_MINUTES + 5)
    for d in (rec, bund, dflt):
        tracker.mark_decision_notified(conn, d, at=past.isoformat(timespec="seconds"))
    assert _m(conn, rec)["suggest"] and _m(conn, bund)["suggest"]
    assert not decisions.auto_confirmable(tracker.get_decision(conn, rec))
    assert not decisions.auto_confirmable(tracker.get_decision(conn, bund))
    assert batch.apply_decision_defaults() == 1
    assert [tracker.get_decision(conn, d)["state"] for d in (rec, bund, dflt)] == ["open", "open", "answered"]
    assert tracker.get_decision(conn, dflt)["answered_by"] == "default-auto"


# --- 「제안대로 n건 보내기」 끝점이 같은 규칙을 본다 --------------------------------------------

def test_accept_takes_recommendations_and_rechecks(conn, resumed):
    iid, (rec, bund, part, dflt) = _issue(conn, REC, BUND, BUND_PART, DFLT)
    code, obj, _loc = decisions.handle_accept_proposals(
        iid, {"d": [f"{rec}:1", f"{bund}:b", f"{part}:b", f"{dflt}:1"]})
    assert code == 200 and obj["ok"] == [rec, bund] and [f["id"] for f in obj["fail"]] == [part, dflt]
    assert "제안이 없는 결정" in obj["fail"][0]["why"] and "다르다" in obj["fail"][1]["why"]
    r = tracker.get_decision(conn, rec)
    assert r["answer_opt"] == 1 and r["answer"].startswith("1) 신발장 옆에 둔다") and r["answered_by"] == "user"
    assert tracker.get_decision(conn, bund)["answer"] == "1) 탈것: 버스 · 2) 도시락: 샌드위치 · 3) 모이는 때: 아홉 시"
    assert resumed == [(iid, {"by": "user", "source": "answer", "dids": [rec, bund]})]


# --- `POST /issues/<id>/decisions/answers`(판단 26, 구현 계약) ----------------------------------

def test_answers_mixed_kinds_one_resume(conn, resumed):
    """보기·글·묶음(덧붙인 글)·현 상태 유지를 한 요청으로 — 결정마다 `[결정]` 줄, 재개는 끝에 한 번."""
    iid, (a, b, c, d, e) = _issue(conn, REC, PLAIN, BUND, FREE, DFLT)
    code, obj, loc = decisions.handle_answers(iid, {
        "d": [str(a), str(b), str(c), str(d)],
        f"d{a}_opt": ["2"], f"d{b}_text": ["삼베로 한다"],
        f"d{c}_b0": ["1"], f"d{c}_b1": ["1"], f"d{c}_b2": ["0"], f"d{c}_note": ["비 오면 미룬다"],
        f"d{d}_opt": ["1"], f"d{d}_sq": ["1"],
    })
    assert code == 200 and loc == f"/issues/{iid}"
    assert obj == {"ok": [a, b, c, d], "fail": [], "open_left": 1, "resume": "waiting"}
    rows = {x: tracker.get_decision(conn, x) for x in (a, b, c, d, e)}
    assert (rows[a]["answer"], rows[a]["answer_opt"]) == ("2) 베란다에 둔다 — 멀다", 2)
    assert (rows[b]["answer"], rows[b]["answer_opt"]) == ("삼베로 한다", None)
    assert rows[c]["answer"] == "1) 탈것: 기차 · 2) 도시락: 샌드위치 · 3) 모이는 때: 아홉 시 — 비 오면 미룬다"
    assert rows[d]["answer_opt"] == 1 and rows[e]["state"] == "open"
    assert {rows[x]["answered_by"] for x in (a, b, c, d)} == {"user"}
    logs = _logs(conn, iid, "[결정]")
    assert len(logs) == 4 and "[결정] 의자 천 → 삼베로 한다" in logs
    assert resumed == [(iid, {"by": "user", "source": "answer", "dids": [a, b, c, d]})]


def test_answers_one_bad_does_not_block_others(conn, resumed):
    iid, (a, b, c, d, e, good) = _issue(conn, REC, PLAIN, BUND, FREE, DFLT, DFLT)
    _other, (foreign,) = _issue(conn, DFLT)
    tracker.answer_decision(conn, e, answer="1) 파랑", answer_opt=1, by="user")
    code, obj, _loc = decisions.handle_answers(iid, {
        "d": [str(a), str(b), str(c), str(d), str(e), str(foreign), "99999999", "x", str(good)],
        f"d{a}_opt": ["9"],                              # 범위 밖
        f"d{c}_b0": ["0"], f"d{c}_b1": ["7"], f"d{c}_b2": ["0"],   # 고른 값이 물음과 안 맞는다
        f"d{d}_opt": ["1"],                              # 「현 상태 유지」 하나뿐 — 맨 번호는 거절(#1326)
        f"d{e}_opt": ["2"], f"d{foreign}_opt": ["1"], f"d{good}_opt": ["1"],
    })                                                   # b 는 칸이 없다 — 빈 답
    assert code == 200 and obj["ok"] == [good]
    why = {f["id"]: f["why"] for f in obj["fail"]}
    assert list(why) == [a, b, c, d, e, foreign, 99999999]
    assert why[a] == "선택지 범위 밖: 9" and why[b] == "빈 답은 저장하지 않는다" and "물음 수" in why[c]
    assert "현 상태 유지" in why[d] and why[e] == "이미 답했다"
    assert why[foreign] == why[99999999] == "이 이슈의 결정이 아니다"
    assert tracker.get_decision(conn, e)["answer_opt"] == 1                   # 먼저 온 답을 덮지 않는다
    assert tracker.get_decision(conn, foreign)["state"] == "open"
    assert resumed == [(iid, {"by": "user", "source": "answer", "dids": [good]})]


def test_answers_all_failed_is_200_without_resume(conn, resumed):
    iid, (a,) = _issue(conn, PLAIN)
    code, obj, loc = decisions.handle_answers(iid, {"d": [str(a)]})
    assert code == 200 and obj["ok"] == [] and obj["open_left"] == 1 and obj["resume"] == ""
    assert loc == f"/issues/{iid}?nx=refused" and resumed == []


@pytest.mark.parametrize("form", [{}, {"d": ["x", ""]}])
def test_answers_without_decisions_is_400(conn, form):
    iid, _ = _issue(conn, PLAIN)
    code, obj, loc = decisions.handle_answers(iid, form)
    assert code == 400 and obj["error"] and loc is None


def test_answers_unknown_issue_is_404(conn):
    code, obj, loc = decisions.handle_answers(987654, {"d": ["1"]})
    assert code == 404 and obj["error"] and loc is None


def test_answers_same_decision_twice_counts_once(conn, resumed):
    iid, (a,) = _issue(conn, PLAIN)
    _c, obj, _l = decisions.handle_answers(iid, {"d": [str(a), str(a)], f"d{a}_opt": ["1"]})
    assert obj["ok"] == [a] and obj["fail"] == []


def test_answers_race_reports_answered(conn, resumed, monkeypatch):
    """검사와 저장 사이에 다른 곳에서 답했다 — 열린 결정에만 쓰니 덮지 않고 「이미 답했다」."""
    iid, (a,) = _issue(conn, PLAIN)
    real = decisions._read_answer

    def slow(row, form, **kw):
        c2 = tracker.connect()
        tracker.answer_decision(c2, a, answer="2) 가죽", answer_opt=2, by="user")
        c2.close()
        return real(row, form, **kw)
    monkeypatch.setattr(decisions, "_read_answer", slow)
    _c, obj, _l = decisions.handle_answers(iid, {"d": [str(a)], f"d{a}_opt": ["1"]})
    assert obj["ok"] == [] and obj["fail"] == [{"id": a, "why": "이미 답했다"}]
    assert tracker.get_decision(conn, a)["answer_opt"] == 2 and _logs(conn, iid, "[결정]") == [] and resumed == []


def test_answers_storage_error_keeps_the_rest(conn, resumed, monkeypatch):
    """한 결정의 저장이 DB 오류로 실패해도 이미 받은 답의 재개는 나간다 — 안 그러면 세션이 그 답을 영영 못 듣는다."""
    import sqlite3
    iid, (a, b, c) = _issue(conn, PLAIN, PLAIN, PLAIN)
    real = tracker.answer_decision

    def flaky(cn, did, **kw):
        if did == b:
            raise sqlite3.OperationalError("database is locked")
        return real(cn, did, **kw)
    monkeypatch.setattr(tracker, "answer_decision", flaky)
    code, obj, _l = decisions.handle_answers(iid, {"d": [str(a), str(b), str(c)], f"d{a}_opt": ["1"],
                                                   f"d{b}_opt": ["1"], f"d{c}_opt": ["1"]})
    assert code == 200 and obj["ok"] == [a, c] and [f["id"] for f in obj["fail"]] == [b]
    assert resumed[0][1]["dids"] == [a, c]


def test_answers_back_marks_refusal(conn, resumed):
    import flow
    iid, (a, b) = _issue(conn, PLAIN, PLAIN)
    _c, _o, loc = decisions.handle_answers(iid, {"d": [str(a)], f"d{a}_opt": ["1"], "back": [flow.NOW_BACK]})
    assert loc == "/issues"
    for back, want in ((flow.NOW_BACK, flow.NOW_REFUSED_LOC), (flow.BACK, flow.FLOW_REFUSED_LOC),
                       ("decisions", "/decisions?nx=refused")):
        _c, _o, loc = decisions.handle_answers(iid, {"d": [str(b)], "back": [back]})
        assert loc == want
    _c, _o, loc = decisions.handle_answers(iid, {"d": [str(b)], "iback": ["/plan"]})
    assert loc == f"/issues/{iid}?back=/plan&nx=refused"


def test_answers_route_json_303_multipart_and_token(monkeypatch, resumed):
    import console
    from helpers import LiveConsole
    conn = tracker.connect()
    iid, (a, b, c) = _issue(conn, PLAIN, DFLT, FREE)
    conn.close()
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    path = f"/issues/{iid}/decisions/answers"
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    js = dict(form, Accept="application/json")

    def enc(**kw):
        return urllib.parse.urlencode(kw).encode()
    with LiveConsole() as con:
        code, _h, text = con.request("POST", path, js, enc(**{"d": a, f"d{a}_opt": 1}))
        assert code == 403 and json.loads(text)["error"]
        code, _h, text = con.request("POST", path, js, enc(token="tok"))
        assert code == 400 and json.loads(text)["error"]
        code, _h, text = con.request("POST", "/issues/987654/decisions/answers", js, enc(token="tok", d=1))
        assert code == 404 and json.loads(text)["error"]
        code, hdrs, text = con.request("POST", path, js, enc(**{"token": "tok", "d": a, f"d{a}_opt": 1}))
        assert code == 200 and "application/json" in hdrs["content-type"]
        assert json.loads(text) == {"ok": [a], "fail": [], "open_left": 2, "resume": "waiting"}
        code, hdrs, _t = con.request("POST", path, form, enc(**{"token": "tok", "d": a, f"d{a}_opt": 1}))
        assert code == 303 and hdrs["location"] == f"/issues/{iid}?nx=refused"
        # 떠날 때의 sendBeacon(FormData)은 multipart 다 — 한글 글도 그대로 들어온다
        bnd = "XbeaconX"
        mp = "".join(f'--{bnd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                     for k, v in (("token", "tok"), ("d", b), (f"d{b}_opt", 1), ("d", c), (f"d{c}_text", "보리")))
        code, hdrs, _t = con.request("POST", path, {"Content-Type": f"multipart/form-data; boundary={bnd}"},
                                     (mp + f"--{bnd}--\r\n").encode())
        assert code == 303 and hdrs["location"] == f"/issues/{iid}"
        # 여럿이 저마다 긴 글이어도 한 요청으로 받는다 — 한 건짜리 폼의 64KB 를 묶음에 그대로 씌우지 않는다
        code, _h, _t = con.request("POST", path, js, enc(token="tok", d=a, pad="가" * 20000))
        assert code == 200
    conn = tracker.connect()
    assert tracker.get_decision(conn, c)["answer"] == "보리" and tracker.get_decision(conn, b)["answer_opt"] == 1
    conn.close()


def test_single_answer_path_unchanged(conn, resumed):
    """검사를 함께 쓰게 되어도 `/decisions/<id>/answer` 는 답한 결정을 다시 고칠 수 있고 재개 인자도 그대로다."""
    iid, (a,) = _issue(conn, PLAIN)
    assert decisions.handle_answer(a, {"opt": ["1"]})[0] == 200
    assert decisions.handle_answer(a, {"opt": ["2"], "text": ["튼튼한 쪽"]})[0] == 200
    r = tracker.get_decision(conn, a)
    assert (r["answer"], r["answer_opt"]) == ("튼튼한 쪽", 2)
    assert '[결정] 의자 천 → 2) 가죽 — "튼튼한 쪽"' in _logs(conn, iid, "[결정]")
    assert resumed == [(iid, {"by": "user", "source": "answer"})] * 2


# --- 산 세션에 넣는 글 --------------------------------------------------------------------

def _answered(conn, n):
    iid = tracker.create(conn, "글 짓기", size="S")
    ids = [tracker.add_decision(conn, iid, title=f"물음 {k}", body="", options=["가", "나"]) for k in range(1, n + 1)]
    for d in ids:
        tracker.answer_decision(conn, d, answer="1) 가", answer_opt=1, by="user")
    return iid, ids


def test_text_for_several_answers(conn):
    iid, ids = _answered(conn, 3)
    assert batch._decision_answer_text(conn, iid, 1, ids[::-1]) == (
        f"[관제소] 이슈 #{iid} 의 결정 3건에 사람이 답했다 — {iid}.1 물음 1 → 1) 가 · {iid}.2 물음 2 → 1) 가 · "
        f"{iid}.3 물음 3 → 1) 가 (남은 결정 1건). `{{wd_bin}}/issue-decisions {iid}` 으로 답 전문을 읽고 이어가라.")


def test_text_lists_five_then_counts(conn):
    iid, ids = _answered(conn, 18)
    t = batch._decision_answer_text(conn, iid, 0, ids)
    assert "결정 18건에" in t and f"{iid}.5 물음 5 → 1) 가 · 외 13건 (남은 결정 0건)" in t and f"{iid}.6 " not in t
    iid, ids = _answered(conn, 5)
    assert "외 " not in batch._decision_answer_text(conn, iid, 0, ids)


def test_text_cuts_title_and_answer(conn):
    iid, ids = _answered(conn, 2)
    long = tracker.add_decision(conn, iid, title="제" * 50, body="", options=["가", "나"])
    tracker.answer_decision(conn, long, answer="답" * 100, by="user")
    t = batch._decision_answer_text(conn, iid, 0, ids + [long])
    assert f"{iid}.3 " + "제" * 40 + " → " + "답" * 80 + " (남은" in t


def test_text_for_one_is_unchanged_and_names_that_decision(conn):
    iid, ids = _answered(conn, 2)
    assert batch._decision_answer_text(conn, iid, 0) == batch._decision_answer_text(conn, iid, 0, [ids[1]])
    assert batch._decision_answer_text(conn, iid, 0, [ids[0]]).startswith(
        f"[관제소] 이슈 #{iid} 의 결정에 사람이 답했다 — {iid}.1 물음 1 → 1) 가 (남은 결정 0건).")


@pytest.mark.parametrize("tags,launch", [("", True), ("wait:decision", True), ("wait:decision", False)])
def test_live_session_hears_once(conn, monkeypatch, tags, launch):
    """답 셋을 한 번에 보내면 산 세션은 글 한 통을 받는다 — 표식 없음, 표식과 발사분, 발사분 없는 표식 세 갈래 모두."""
    import notify
    import test_decision_answer_live_2098 as live
    posts = []
    monkeypatch.setattr(peersock, "post", lambda sock, text, **kw: posts.append(text))
    monkeypatch.setattr(notify, "emit", lambda *a, **k: True)
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: pytest.fail("산 세션이 있는데 띄웠다"))
    iid, dids = live._issue(conn, tags=tags, n=3, launch=launch)
    live._live()
    form = {"d": [str(d) for d in dids], **{f"d{d}_opt": ["1"] for d in dids}}
    _c, obj, _l = decisions.handle_answers(iid, form)
    assert obj["ok"] == dids and obj["resume"] == "delivered"
    assert len(posts) == 1 and f"이슈 #{iid} 의 결정 3건에 사람이 답했다" in posts[0]


def test_live_session_hears_partial_answers_once(conn, monkeypatch):
    """일부만 보내도 한 통이고 남은 수를 함께 말한다."""
    import test_decision_answer_live_2098 as live
    posts = []
    monkeypatch.setattr(peersock, "post", lambda sock, text, **kw: posts.append(text))
    iid, dids = live._issue(conn, tags="wait:decision", n=3)
    live._live()
    decisions.handle_answers(iid, {"d": [str(d) for d in dids[:2]], **{f"d{d}_opt": ["1"] for d in dids[:2]}})
    assert len(posts) == 1 and "결정 2건에" in posts[0] and "(남은 결정 1건)" in posts[0]


# --- 답은 저장됐는데 그 뒤가 실패한다 ---------------------------------------------------------

def _log_breaks(monkeypatch):
    import sqlite3
    real = tracker.add_log

    def broken(c, iid, text, **kw):
        if text.startswith(("[결정]", "[모두 제안대로]")):
            raise sqlite3.OperationalError("database is locked")
        return real(c, iid, text, **kw)
    monkeypatch.setattr(tracker, "add_log", broken)


def test_log_failure_after_the_store_still_tells_the_session(conn, resumed, monkeypatch, capsys):
    """답이 저장된 뒤 로그 한 줄이 실패해도 받은 것이다 — 실패로 치면 재개가 안 불리고, 다시 보내면 「이미 답했다」라 세션이 그 답을 영영
    못 듣는다. 한 건 답·여러 답·제안대로가 같다."""
    _log_breaks(monkeypatch)
    iid, (a, b) = _issue(conn, DFLT, PLAIN)
    code, obj, _loc = decisions.handle_answers(iid, {"d": [str(a), str(b)], f"d{a}_opt": ["1"], f"d{b}_opt": ["2"]})
    assert (code, obj["ok"], obj["fail"]) == (200, [a, b], []) and [kw["dids"] for _i, kw in resumed] == [[a, b]]
    iid, (a, b) = _issue(conn, DFLT, REC)
    code, obj, _loc = decisions.handle_accept_proposals(iid, {"d": [f"{a}:2", f"{b}:1"]})
    assert (code, obj["ok"], obj["fail"]) == (200, [a, b], []) and resumed[-1][1]["dids"] == [a, b]
    iid, (a,) = _issue(conn, DFLT)
    assert decisions.handle_answer(a, {"opt": ["1"]})[0] == 200 and resumed[-1][0] == iid and len(resumed) == 3
    assert tracker.get_decision(conn, a)["state"] == "answered" and capsys.readouterr().err.count("로그") == 4


@pytest.mark.parametrize("path", ["answers", "accept"])
def test_store_failure_is_never_counted_as_received(conn, resumed, monkeypatch, path):
    """저장 자체가 실패한 결정은 ok 에 없고 열린 채다. 먼저 저장된 답의 재개는 그래도 불린다."""
    import sqlite3
    iid, (a, b, c) = _issue(conn, DFLT, REC, DFLT_REC)
    real = tracker.answer_decision

    def broken(cn, did, **kw):
        if did == b:
            raise sqlite3.OperationalError("database is locked")
        return real(cn, did, **kw)
    monkeypatch.setattr(tracker, "answer_decision", broken)
    if path == "answers":
        got = decisions.handle_answers(iid, {"d": [str(x) for x in (a, b, c)], f"d{a}_opt": ["2"], f"d{b}_opt": ["1"], f"d{c}_opt": ["2"]})
    else:
        got = decisions.handle_accept_proposals(iid, {"d": [f"{a}:2", f"{b}:1", f"{c}:2"]})
    assert got[0] == 200 and got[1]["ok"] == [a, c] and [x["id"] for x in got[1]["fail"]] == [b] and "이미 답했다" not in got[1]["fail"][0]["why"]
    assert tracker.get_decision(conn, b)["state"] == "open" and [kw["dids"] for _i, kw in resumed] == [[a, c]]
