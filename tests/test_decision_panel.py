"""결정 판 서버 함수(이슈 #2349 Task 4, 설계 #2280 판단 37·38·39·52·53·58·65·76·80·81·82, 문항 28·29, 빈칸 10) —
보기 줄·미리 고름·현 상태 유지 「또는」·자유 글·결정 여럿, 앞 기록 두 줄·첫 주소, 판 줄과 주 단추 첫 글, 밀어 두기 돌아올 곳."""
import json
import re

import pytest

import decision_panel as dp
import decisions
import tracker

SEED = ("[결정 필요] 빌드 확인 화면 시안 승인 — 시안 2회차가 나왔다 — 1) 시안: A 이대로 승인 / B 고칠 곳을 적는다 · "
        "2) 범위 예외: A 이번 판에 넣지 않는다 / B 이번 판에 넣는다 · 기본값(답 없으면): 1) A 2) A")
ISSUE = {"id": 7, "title": "빌드 확인 화면"}


class _Row(dict):
    """sqlite3.Row 처럼 `row["options"]` 가 JSON 글인 행(`tests/test_decide_inline.py` 의 `_Row` 꼴)."""
    def __getitem__(self, k):
        v = dict.__getitem__(self, k)
        return json.dumps(v, ensure_ascii=False) if k == "options" else v


def _row(text, did=11, seq=1, log_id=40, issue_id=7, deferred_at=None):
    p = tracker.parse_decision(text)
    return _Row(id=did, issue_id=issue_id, log_id=log_id, seq=seq, title=p["title"], body=p["body"],
                options=p["options"] + [tracker.STATUS_QUO_LABEL], default_opt=p["default_opt"],
                default_note=p["default_note"], deferred_at=deferred_at)


def _render(rows, **kw):
    kw.setdefault("prior", {})
    return dp.render("T", ISSUE, rows, **kw)


def _go(html):
    return re.search(r'<button type="button" class="dp-go"[^>]*>(.*?)</button>', html)


def test_bundle_radios_prechecked_and_tagged():
    r = _row(SEED)
    assert decisions.parse_bundle(r)["picks"] == [0, 0]            # 씨앗이 묶음으로 읽힌다
    h = _render([r])
    for f in ("b0", "b1"):
        radios = re.findall(rf'<input type="radio" name="d11_{f}"[^>]*>', h)
        assert len(radios) == 2
        assert "checked" in radios[0] and "checked" not in radios[1]
    assert h.count('dp-sug">제안') == 2
    assert not re.search(r"\sid=", h) and " for=" not in h          # `data-iid=`·`data-did=` 는 id 속성이 아니다
    assert h.startswith('<form class="dp" data-dkey="dec-7" data-iid="7"') and 'action="/decisions"' in h
    assert '<input type="hidden" name="back" value="now">' in h and '<p class="dp-it" data-fr-head>#7 빌드 확인 화면</p>' in h
    assert 'data-kind="bundle"' in h and 'data-prop="b"' in h


def test_send_line_and_go_label():
    r = _row(SEED)
    h = _render([r])
    send = re.search(r'<p class="dp-send" data-send>(.*?)</p>', h).group(1)
    assert "<b>이대로 승인</b>" in send and "<b>이번 판에 넣지 않는다</b>" in send
    go = _go(dp.acts("T", 7, [r]))
    assert go.group(1) == "제안대로 답하기 (물음 2)" and "disabled" not in go.group(0)


def test_status_quo_moves_to_or_box():
    r = _row("[결정 필요] 화면 꼴 — 1) 그대로 2) 바꾼다 · 기본값(답 없으면): 1", did=12)
    h = _render([r])
    assert re.findall(r'<input type="radio" name="d12_opt" value="(\d)"', h) == ["1", "2"]
    orbox = h[h.index('class="dp-q dp-or"'):]
    assert '<legend>또는</legend>' in orbox and 'type="checkbox" name="d12_sq" value="3"' in orbox
    assert "위에서 고른 것 대신 이것만 보낸다" in orbox
    assert 'name="d12_opt" value="3"' not in h
    assert 'data-prop="1"' in h and 'data-sq="3"' in h
    assert _go(dp.acts("T", 7, [r])).group(1) == "제안대로 답하기"


def test_no_proposal_locks_go():
    r = _row("[결정 필요] 화면 꼴 — 1) 그대로 2) 바꾼다", did=13)
    h = _render([r])
    assert "checked" not in h
    go = _go(dp.acts("T", 7, [r]))
    assert "disabled" in go.group(0) and go.group(1) == "물음 1개 중 0개 골랐다"
    assert "고른 보기 없음" in h


def test_free_text_decision():
    r = _row("[결정 필요] 리포트 이름을 무엇으로 할까", did=14)
    h = _render([r])
    assert '<textarea name="d14_text" aria-label="답">' in h and 'data-kind="free"' in h
    go = _go(dp.acts("T", 7, [r]))
    assert go.group(1) == "답 보내기" and "disabled" in go.group(0)


def test_two_decisions_one_form():
    a = _row(SEED, did=21, seq=1)
    b = _row("[결정 필요] 화면 꼴 — 1) 그대로 2) 바꾼다 · 기본값(답 없으면): 1", did=22, seq=2)
    h = _render([a, b])
    assert h.count('<form class="dp"') == 1 and h.count('<fieldset class="dp-d"') == 2
    assert '<legend class="dp-dt">빌드 확인 화면 시안 승인</legend>' in h and '<legend class="dp-dt">화면 꼴</legend>' in h
    assert h.count("<br>") >= 1 and "화면 꼴: <b>그대로</b>" in h
    assert _go(dp.acts("T", 7, [a, b])).group(1) == "제안대로 답하기 (결정 2)"


def test_two_decisions_one_without_proposal_counts_done():
    a = _row(SEED, did=21, seq=1)
    b = _row("[결정 필요] 화면 꼴 — 1) 그대로 2) 바꾼다", did=22, seq=2)
    go = _go(dp.acts("T", 7, [a, b]))
    assert go.group(1) == "답하기 (결정 2 중 1)" and "disabled" not in go.group(0)


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    yield c
    c.close()


def test_prior_lines_skip_machine_lines(conn):
    """계획 글은 「`[인계 잠금] x`·`요약 둘째`·`[머지 훅] y`·`요약 첫째` 순으로 쓰면 [첫째, 둘째]」였다 — 그 차례로 쓰면 오래된 것
    먼저가 [둘째, 첫째] 라 API 계약(오래된 것 먼저)과 어긋난다. 결정에서 거슬러 읽는 차례로 적은 목록으로 보고 쓰는 차례를 뒤집었다."""
    iid = tracker.create(conn, "결정 이슈", size="S")
    for t in ("요약 첫째", "[머지 훅] y", "요약 둘째", "[인계 잠금] x"):
        tracker.add_log(conn, iid, t)
    lid = tracker.add_log(conn, iid, f"{tracker.DECISION_PREFIX} 고를 것 — 1) 가 2) 나")
    got = dp.prior_lines(conn, {"issue_id": iid, "log_id": lid})
    assert [t for _hm, t in got] == ["요약 첫째", "요약 둘째"]
    assert all(re.fullmatch(r"\d\d:\d\d", hm) for hm, _t in got)
    assert dp.prior_lines(conn, {"issue_id": iid, "log_id": None}) == []


def test_first_url_and_open_line():
    assert dp.first_url(["검토 페이지 https://h/x.html 를 본다"]) == ("페이지", "https://h/x.html")
    assert dp.first_url(["https://h.example/a."]) == ("h.example", "https://h.example/a")
    assert dp.first_url(["주소 없음"]) is None
    r = _row("[결정 필요] 시안 확인 — 검토 페이지 https://h/x.html 를 본다 — 1) 승인 2) 고친다 · 기본값(답 없으면): 1", did=15)
    h = _render([r])
    assert "페이지 열기 — 새 탭" in h and 'href="https://h/x.html" target="_blank" rel="noopener"' in h
    assert 'href="/issues/7#log40"' in h and "결정 앞 기록 전부 보기 — 이슈 기록" in h
    plain = _render([_row("[결정 필요] 화면 꼴 — 1) 그대로 2) 바꾼다", did=16)])
    assert "새 탭" not in plain and "결정 앞 기록 전부 보기" in plain


def test_prior_lines_are_drawn_in_panel():
    r = _row(SEED)
    h = _render([r], prior={11: [("09:10", "요약 <첫째>"), ("09:12", "요약 둘째")]})
    assert '<p class="dp-l"><span class="num">09:10</span> 요약 &lt;첫째&gt;</p>' in h


def test_session_word():
    assert dp.session_word(True, True) == "세션이 답을 기다린다"
    assert dp.session_word(False, True) == "답하면 세션이 이어 뜬다"
    assert dp.session_word(False, False) == "답은 다음 회차가 읽는다"


def test_tail_words():
    r = _row(SEED)
    t = dp.tail([r], live=False, wait_tag=True, age="16분째")
    assert t == ('<span class="nw-k st-warn">결정</span> · 물음 2 · <span class="num">16분째</span> · 답하면 세션이 이어 뜬다')
    two = dp.tail([r, _row(SEED, did=12)], live=True, wait_tag=False, age="")
    assert "결정 2건" in two and "세션이 답을 기다린다" in two
    snz = dp.tail([_row(SEED, deferred_at="2026-12-01T00:00:00")], live=False, wait_tag=False, age="")
    assert snz.startswith('<span class="nw-k st-mute">밀어 둔 결정</span>')


def test_deferred_panel_offers_raise():
    r = _row(SEED, deferred_at="2026-12-01T00:00:00")
    a = dp.acts("T", 7, [r], deferred=True)
    assert 'name="on" value="0"' in a and "되올리기" in a and 'name="on" value="1"' not in a
    assert 'action="/decisions/11/defer"' in a and '<input type="hidden" name="back" value="now">' in a
    assert 'href="/decisions?d=11"' in a and 'href="/issues/7"' in a
    assert "밀어 둔 결정 — 답하지 않으면" in _render([r], deferred=True)
    live = dp.acts("T", 7, [_row(SEED)])
    assert 'name="on" value="1"' in live and "밀어 두기" in live and 'data-rp-primary' in live


def test_handle_defer_honours_back(conn):
    iid = tracker.create(conn, "밀어 둘 이슈", size="S")
    did = tracker.add_decision(conn, iid, title="고를 것", body="b", options=["가", "나"])
    assert decisions.handle_defer(did, {"on": ["1"], "back": ["now"]}) == (200, "", "/")
    code, _msg, loc = decisions.handle_defer(did, {"on": ["0"]})
    assert code == 200 and loc.startswith(f"/decisions?d={did}")


def test_status_quo_proposal_is_prechecked():
    """리뷰 I1 — 제안이 「현 상태 유지」면 그 상자를 미리 켜고(라디오는 아무것도 안 고른다), 주 단추는 「현 상태 유지로 답하기」
    (decpanel.js `label` 과 같은 글), 「보낼 답」은 현 상태 유지 머리를 굵게 싣는다. 다른 물음은 흐린다(`off`)."""
    r = _row("[결정 필요] 화면 꼴 — 1) 그대로 2) 바꾼다", did=15)
    r["default_opt"] = 3                                             # 3 = 덧붙은 현 상태 유지
    assert decisions.decision_model(r)["proposal"]["opt"] == 3
    h = _render([r])
    assert not re.search(r'<input type="radio"[^>]*checked', h)
    assert re.search(r'<input type="checkbox" name="d15_sq" value="3"[^>]*checked', h)
    assert 'data-prop="3"' in h and 'data-sq="3"' in h
    assert 'class="dp-q off"' in h
    sq_head = decisions.split_label(tracker.STATUS_QUO_LABEL)["head"]
    send = re.search(r'<p class="dp-send" data-send>(.*?)</p>', h).group(1)
    assert send == f"보낼 답 — <b>{sq_head}</b>"
    go = _go(dp.acts("T", 7, [r]))
    assert go.group(1) == "현 상태 유지로 답하기" and "disabled" not in go.group(0)
    # 결정 여럿 — 현 상태 유지 제안도 「제안대로」에 든다(decpanel.js `same` 과 같은 규칙)
    a = _row(SEED, did=21, seq=1)
    assert _go(dp.acts("T", 7, [a, r])).group(1) == "제안대로 답하기 (결정 2)"
