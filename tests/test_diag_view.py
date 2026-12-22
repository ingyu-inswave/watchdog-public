"""이슈 진단 그리기(이슈 #20018 판 3) — 머리 줄의 결론·근거·고치는 자리와 시트 조각 `GET /issues/N/diag?on=flow`.

글과 판정은 `test_diagnose.py` 가 잰다. 여기는 그것이 화면에 어떻게 서는지만 본다."""
import re

import pytest

import diagnose
import issues
import next_view as nv
import preflight
import sessionlist
import tracker
from test_diagnose import _issue, _job, _log, _merge, _pans, _quiet, _until  # noqa: F401
from test_next_view import TOKEN, _hidden, _launch_forms, conn, lc  # noqa: F401


@pytest.fixture(autouse=True)
def snap(monkeypatch):
    """세션 목록을 다 모은 콘솔 — 머리 줄이 「확인 중」에 서지 않는다."""
    monkeypatch.setattr(sessionlist, "_assembled", lambda *a, **k: (([], [], 0), None))
    monkeypatch.setattr(sessionlist, "list_state", lambda stale: "ok")
    monkeypatch.setattr(issues, "_registry_once", lambda: ([], ""))


def _line(conn, iid, **kw):
    return nv.render_head_for(conn, iid, token="T", registry=((), ""), **kw)[0]


def _open(h):
    return '<details class="dg-d" data-fresh-ok open>' in h


def _radios(h):
    return re.findall(r'<input type="radio" name="end" value="([^"]+)" required( checked)?>', h)


def test_healthy_line_is_folded_with_six_rows_in_order(conn):
    iid = _issue(conn, state="doing", body=_pans("끝남 08ee24e271", _until(6)), rounds=1)
    h = _line(conn, iid)
    assert not _open(h) and 'class="nx-line dg-own dg-q"' in h and "· 어긋남" not in h and "<form" not in h
    assert re.findall(r"<dt>([^<]+)</dt>", h) == ["판 장부", "이슈 상태", "산 세션", "열린 결정", "머지", "예약"]
    assert "<b>이상 없음</b>" in h and h.index('class="dg-t"') < h.index('class="dg-ev"')


def test_issue_whose_pans_are_done_is_open_and_closes_as_done(conn):
    iid = _issue(conn, state="doing", body=_pans("끝남 08ee24e271", "끝남 95a6fd1efa"), rounds=1)
    h = _line(conn, iid)
    assert _open(h) and h.count("· 어긋남") == 1 and "누르면 바뀌는 것" in h
    assert _radios(h) == [("완료", " checked"), ("절단", ""), ("인계", "")]
    form = re.search(r'<form class="dg-close".*?</form>', h, re.S).group(0)
    assert f'id="dgc-{iid}" action="/issues/{iid}/state" method="post" data-dg-do="close"' in form
    assert _hidden(form) == {"token": "T", "state": "done", "was": "doing", "back": "/issues"}
    assert f'form="dgc-{iid}" class="btn sm"' in form and "<span data-dg-lab>완료로 닫기</span>" in form
    assert "닫힘(완료)" in form and not _launch_forms(h)
    # 서버가 잠그지 않는다 — 스크립트가 없어도 눌리고, 안 고르면 `required` 가 막는다
    assert "disabled" not in form


def test_merged_but_open_issue_makes_the_person_choose(conn):
    iid = _issue(conn, state="doing", rounds=1, age_h=30)
    _merge(conn, iid, "merged", age_h=20)
    _log(conn, iid, "남은 일 <b>하나</b>", age_h=19)
    h = _line(conn, iid)
    assert [c for _n, c in _radios(h)] == ["", "", ""] and "<span data-dg-lab>닫기</span>" in h
    assert f'data-dg-hint="{iid}">끝난 방식을 고르면 닫을 수 있다' in h
    # 단추마다 한 묶음, 어느 단추의 것인지 머리가 말한다. 띄우기는 채운 단추가 아니다
    assert "「닫기」 단추를 누르면 바뀌는 것" in h and "「다시 띄우기」 단추를 누르면 바뀌는 것" in h
    assert 'class="btn sm ghost nx-b" data-nav-main' in _launch_forms(h)[0][2]
    assert "남은 일 &lt;b&gt;하나" in h and "<b>하나" not in h
    # 화면에서 닫았다 취소한 두 줄은 남은 일을 가리지 않는다
    for text in (f"[완료{issues.CLOSE_LOG_TAIL}", issues.UNDO_LOG):
        _log(conn, iid, text)
        assert "남은 일 &lt;b&gt;하나" in _line(conn, iid)


def test_locked_launch_says_why(conn, monkeypatch):
    iid = _issue(conn)
    monkeypatch.setattr(issues, "_migrate_hold_line", lambda row: "이관 중이라 띄우지 않는다")
    h = _line(conn, iid)
    assert not _launch_forms(h) and "disabled>" in h and 'class="dg-hint">이관 중이라 띄우지 않는다' in h


def test_taken_head_keeps_its_words_and_the_conclusion_opens_the_evidence(conn):
    iid = _issue(conn, state="doing", rounds=1)
    tracker.add_decision(conn, iid, title="고를 것", body="b")
    got, frag = nv._prep(conn, iid, registry=((), ""))
    got["next"] = {"kind": "rep", "iid": iid, "also": [], "action": {"kind": "report"},
                   "hit": {"kind": "rep", "iid": iid, "rid": 7, "rtitle": "1차", "at": "2026-12-01T10:00:00", "verdict": ""}}
    got["launch"]["branch"] = "other"
    h = nv.render_line(got, token="T", frag=frag)
    summary = h[h.index("<summary"):h.index("</summary>")]
    assert 'class="nx-line dg-tk"' in h and "안 본 리포트" in summary and "리포트 열기" in h
    inner = h[h.index('class="dg-in"'):h.index('class="what"')]
    assert inner.index('class="dg-f"') < inner.index("<dt>판 장부</dt>") and got["launch"]["diag"].first in inner


def test_taken_head_on_a_broken_issue_still_offers_the_close(conn):
    iid = _issue(conn, state="doing", body=_pans("끝남 08ee24e271"), rounds=1)
    got, frag = nv._prep(conn, iid, registry=((), ""))
    got["next"] = {"kind": "rep", "iid": iid, "also": [], "action": {"kind": "report"},
                   "hit": {"kind": "rep", "iid": iid, "rid": 7, "rtitle": "1차", "at": "2026-12-01T10:00:00", "verdict": ""}}
    got["launch"]["branch"] = "other"
    h = nv.render_line(got, token="T", frag=frag)
    assert _open(h) and 'data-dg-do="close"' in h[h.index('class="dg-in"'):]
    assert f'form="dgc-{iid}" class="btn sm ghost nx-b"' in h         # 채운 단추는 앞선 할 일 하나다


def test_reservation_measures_later_and_does_not_grow_a_warning_row(conn, monkeypatch):
    """예약 갈래도 본문 자원을 재지만 첫 그림은 안 재고(조각이 이어 잰다), 경고 줄과 접이의 `pf_seen` 은 그대로다."""
    monkeypatch.setattr(preflight, "extract_resources", lambda body: [{"kind": "path", "label": "/srv/none.sh"}])
    calls = []
    monkeypatch.setattr(preflight, "probe", lambda r, **kw: calls.append(1) or [
        {"label": "/srv/none.sh", "ok": False, "detail": "경로 없음"}])
    iid = _issue(conn, state="doing", body=_pans(_until(6)), rounds=1)
    h, fold, _out = nv.render_head_for(conn, iid, token="T", registry=((), ""))
    assert calls == [] and f'data-frag="/issues/{iid}/todoline' in h and "떠도 막힌다" not in h
    h = nv.render_line_for(conn, iid, token="T", measure=True, registry=((), ""))
    assert calls == [1] and "data-frag" not in h and "떠도 막힌다 — /srv/none.sh: 경로 없음" in h
    assert "warnrow" not in h and 'name="pf_seen" value=""' in fold


def test_diagnosis_failure_does_not_take_the_launch_away(conn, monkeypatch):
    iid = _issue(conn)
    monkeypatch.setattr(nv.diagnose, "of", lambda *a, **k: 1 / 0)
    h = _line(conn, iid)
    assert "진단을 읽지 못했다 — ZeroDivisionError" in h and len(_launch_forms(h)) == 1


def test_conclusion_stands_while_the_session_list_is_still_gathered(conn, monkeypatch):
    """닫거나 취소한 직후에는 세션 목록을 새로 모은다 — 그동안 「확인 중」만 서면 방금 한 일이 안 보인다. 단추는 다 모은 뒤다(판단 41)."""
    monkeypatch.setattr(sessionlist, "list_state", lambda stale: "pending")
    iid = _issue(conn, state="doing", body=_pans("끝남 08ee24e271"), rounds=1)
    h = _line(conn, iid)
    assert "다 끝났는데 안 닫혔다" in h and "세션 물음은 확인 중" in h and "data-frag" in h and "<form" not in h
    tracker.update(conn, iid, state="done", end_kind="완료")
    h = _line(conn, iid)
    assert "끝남 · " in h and "data-frag" not in h and "확인 중" not in h


# ── 시트 조각 ───────────────────────────────────────────────────────────────

def test_sheet_fragment_is_open_and_its_foot_can_move(conn):
    iid = _issue(conn, state="doing", body=_pans("끝남 08ee24e271"), rounds=1)
    h = nv.render_diag_for(conn, iid, token="T", registry=((), ""))
    assert h.startswith('<div class="dgn"') and f'data-dg="{iid}"' in h and "<details" not in h and h.count("<dt>") == 9
    assert f'data-src="/issues/{iid}/diag?on=flow&amp;measure=1"' in h and "data-frag" not in h
    foot = h[h.index('class="dg-foot"'):]
    # 단추는 폼 밖 바닥에 있고 `form=` 으로 폼을 가리킨다 — 시트가 바닥 자리로 옮겨도 고른 방식이 함께 간다
    assert f'form="dgc-{iid}"' in foot and "</form>" not in foot
    assert _hidden(h)["back"] == "/issues" and 'id="launch"' not in h      # 이슈 목록으로 돌아온다(`DIAG_ON`)


def test_sheet_fragment_launch_goes_through_the_one_launch_form(conn, tmp_path):
    iid = _issue(conn, state="doing", rounds=1)
    _job(tmp_path, "b0000001", "done")
    h = nv.render_diag_for(conn, iid, token="T", registry=((), ""))
    (action, _attrs, body), = _launch_forms(h)
    assert action == f"/issues/{iid}/session" and _hidden(body)["quick"] == "1" and _hidden(body)["back"] == "flow"
    assert "띄울 차례 · 1회차 끝남" in h and "다시 띄우기" in h[h.index('class="dg-foot"'):]


def test_sheet_fragment_answers_before_it_measures(conn, monkeypatch):
    monkeypatch.setattr(preflight, "extract_resources", lambda body: [{"kind": "path", "label": "/x"}])
    calls = []
    monkeypatch.setattr(preflight, "probe", lambda r, **kw: calls.append(1) or [{"label": "/x", "ok": True, "detail": ""}])
    iid = _issue(conn)
    h = nv.render_diag_for(conn, iid, token="T", registry=((), ""))
    assert calls == [] and f'data-frag="/issues/{iid}/diag?on=flow&amp;measure=1"' in h and "확인 중" in h
    h = nv.render_diag_for(conn, iid, token="T", measure=True, registry=((), ""))
    assert calls == [1] and "data-frag" not in h


def test_sheet_fragment_offers_nothing_while_sessions_are_unknown(conn, monkeypatch):
    iid = _issue(conn, state="doing", body=_pans("끝남 08ee24e271"), rounds=1)
    monkeypatch.setattr(sessionlist, "list_state", lambda stale: "pending")
    h = nv.render_diag_for(conn, iid, token="T", registry=((), ""))
    # 단추가 없어도 바닥 묶음은 선다 — 시트가 먼저 옮겨 두면 다 모은 조각의 단추가 그 자리로 온다
    assert "<form" not in h and f'data-dg-foot="{iid}"></div>' in h and "data-frag" in h


def test_sheet_fragment_route(lc, conn):      # noqa: F811
    iid = _issue(conn)
    code, body = lc.get(f"/issues/{iid}/diag?on=now")      # 열린 옛 「지금」 쪽이 보내는 값도 받는다(`flow` 로 떨어진다, 이슈 #20235)
    assert code == 200 and 'class="dgn"' in body
    assert lc.get("/issues/999999/diag?on=flow")[0] == 404
    assert lc.post(f"/issues/{iid}/diag", {}, token=TOKEN)[0] == 404


def test_closed_issue_with_an_unread_report_still_says_when_and_how_it_ended(conn):
    """이슈 #20621 — 안 본 리포트가 머리 줄을 차지해도 끝난 때와 방식은 보인다(접힌 근거 밖). 쪽과 조각이 같다."""
    iid = _issue(conn, state="doing", rounds=1)
    tracker.add_report(conn, iid, "1차", 10)
    tracker.update(conn, iid, state="done", end_kind="인계")
    for h in (_line(conn, iid), nv.render_line_for(conn, iid, token="T", registry=((), ""))):
        assert 'class="nx-line dg-tk"' in h and "안 본 리포트" in h
        shown = h[h.index('<div class="what">'):]
        assert re.search(r'<p class="also">끝남\(인계\) · [^<]+</p>', shown), shown


def test_closed_issue_with_unread_report_and_unread_work_still_says_it_ended(conn, monkeypatch):
    iid = _issue(conn, state="doing", rounds=1)
    tracker.add_report(conn, iid, "1차", 10)
    tracker.update(conn, iid, state="done", end_kind="완료")
    monkeypatch.setattr(diagnose, "_left_work", lambda conn, row: None)
    h = _line(conn, iid)
    assert re.search(r'<p class="also">끝남 · [^<]+</p>', h[h.index('<div class="what">'):])
