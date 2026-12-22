"""요건 카드(이슈 #1556, Task 14 1부) — 이슈 상세 「관계」 칸의 요건 접이·요건 줄·지정 제안 줄·지정과 달기 폼, 그리고
`POST /issues/<id>/req` 의 `fmt=json`·PRG·`op=demote`.

모양의 계약은 승인된 시안 r2(`specs/2026-11-08-requirement-card-mockups/decisions.md`)다. 화면 이름은 사용자가 정한
그대로(요청자·요건 해제·요건 변경·요건으로 지정·경과 한눈에 보기)이고 옛 이름이 화면에 남지 않는지도 잰다."""
import json
import re
from urllib.parse import parse_qs, urlencode

import pytest

import issue_file
import issue_report
import issues
import req_card
import requirement
import tracker
import ui

TOK = "tok"
_OLD_NAMES = ("넘긴 사람", "떼기", "옮기기", "요건으로 올리기", "시간순으로 묶어 읽기", "결정 카드")


def _new(conn, title="이슈", **kw):
    kw.setdefault("size", "S")
    return tracker.create(conn, title, **kw)


def _report(conn, iid, title="r", files=None, **meta):
    return issue_report.save_with_bundle(conn, iid, title, b"<html></html>", files or {}, **meta)


def _check(*qs):
    return json.dumps({"questions": [{"text": t, "kind": k, "evidence": e} for t, k, e in qs]},
                      ensure_ascii=False).encode()


def _detail(iid, **kw):
    code, html = issues.render_issue_detail(TOK, iid, agents=[], **kw)
    assert code == 200
    return html


def _side(html):
    return html.split('<aside class="id-side"', 1)[1].split("</aside>", 1)[0]


def _card(html):
    """요건 이슈의 요건 접이(`#req`, 이슈 #20621 — 관계 칸의 요건 줄을 펴면 선다)."""
    side = _side(html)
    assert '<details class="ifo rl-req" id="req" ' in side
    return side.split('<details class="ifo rl-req" id="req" ', 1)[1].split('<details class="ifo', 1)[0].split('<details class="ifo rl-ed"', 1)[0]


def _row(html):
    """달린 이슈의 요건 줄(`#req`)."""
    return re.search(r'<a class="rl" id="req" .*?</a>', _side(html), re.S).group(0)


def _edit(html):
    """「관계 고치기」(관계가 없으면 「관계 만들기」) 접이."""
    return _side(html).split('<details class="ifo rl-ed"', 1)[1].split("</section><!--/rel-->", 1)[0]


def _post(iid, **form):
    pairs = []
    for k, v in form.items():
        pairs += [(k, x) for x in (v if isinstance(v, list) else [v])]
    return issues.handle_req(iid, parse_qs(urlencode(pairs)))


def _json(iid, **form):
    code, body, loc = _post(iid, fmt="json", **form)
    assert loc == ""
    return code, json.loads(body)


# ── 화면: 요건 카드 ──────────────────────────────────────────────────────────────────────

def _req(conn, **kw):
    kw.setdefault("requester", "백운학 <whbaek@example.com>")
    kw.setdefault("recipient", "KB WGear 담당 개발자")
    return _new(conn, "디바이스 공유 요건", is_req=1, **kw)


def test_requirement_card_sits_first_in_side_with_people(conn):
    r = _req(conn)
    html = _detail(r)
    side = _side(html)
    assert side.index('id="req"') < side.index('id="iset"')            # 판단 1 — 설정 블록 위
    card = _card(html)
    assert "요청자" in card and "받는 사람" in card
    assert '<span title="whbaek@example.com">백운학</span>' in card       # 판단 42 — 이름만, 주소는 title
    assert "KB WGear 담당 개발자" in card
    assert 'name="op" value="set"' in card and 'name="set" value="requester"' in card
    assert "req-digest" in card and "경과 한눈에 보기" in card
    assert 'name="op" value="demote"' in card and "요건 내리기" in card
    assert "아직 점검이 없다" in card and "아직 없다. 이 요건에서 일한 세션이" in card
    for old in _OLD_NAMES:
        assert old not in card, old


def test_requirement_card_empty_recipient_hint(conn):
    r = _req(conn, recipient="", requester="")
    card = _card(_detail(r))
    assert "비어 있으면 받는 사람 점검을 돌리기 전에 일한 세션이 채운다" in card
    assert card.count('<span class="none">비어 있음</span>') >= 2


def test_requirement_card_questions_grouped_and_escaped(conn):
    r = _req(conn)
    a = _new(conn, "달림", req_id=r)
    feats = [(f"기능 물음 {n} `api()` <b>x</b>", "기능", f"근거 {n}") for n in range(1, 8)]
    _report(conn, a, "4회 핀패드 반영", {requirement.CHECK_FILE: _check(
        *feats, ("빠진 결과물", "납품물", "e"), ("오타", "문서", "e"))})
    tracker.add_decision(conn, a, title="답 기다림", body="", options=["가"])
    card = _card(_detail(r))
    assert '<a href="#req-q">물음 9</a>' in card and '<a href="#req-i">이슈 1</a>' in card
    assert 'id="req-q"' in card and 'id="req-i"' in card and 'id="req-r"' in card
    # 이스케이프 먼저, 백틱 짝만 <code>
    assert "<code>api()</code>" in card and "&lt;b&gt;x&lt;/b&gt;" in card and "<b>x</b>" not in card
    # 종류 순서 기능 → 납품물 → 문서, 번호는 종류마다 1부터
    assert card.index('class="rq-kind">기능') < card.index('class="rq-kind">납품물') < card.index("문서 <span")
    assert card.index("기능 물음 5") < card.index("여섯째부터는 결정으로 안 올라간다") < card.index("기능 물음 6")
    assert f'href="/issues/{a}#idec">#{a}</a> 답 기다리는 결정 1' in card
    assert "빠진 결과물 — 결정으로 안 올라간다" in card and "일한 세션이 그 회차에 고친다" in card
    assert card.count('<details class="rq-q">') == 9
    assert '<button type="button" class="btn sm ghost rq-all" hidden>물음 전문 펼치기</button>' in card
    assert "회차 끝 점검" in card and "4회 핀패드 반영" in card
    assert "비교본 없음 — 첫 회차이거나 바뀐 가이드가 없었다" in card
    assert "점검 없이 올라간" not in card                               # 판단 29 — N=0 이면 줄이 없다


def test_requirement_card_compare_first_action(conn):
    r = _req(conn)
    a = _new(conn, "달림", req_id=r)
    rid = _report(conn, a, "회차", {requirement.CHECK_FILE: _check(("q", "기능", "e")),
                                   "compare/index.html": b"<html></html>"})
    card = _card(_detail(r))
    assert f'href="/issues/{a}/report/{rid}/a/compare/index.html">' in card and "바뀐 부분 보기" in card
    assert card.index("바뀐 부분 보기") < card.index('class="rq-kind"')
    assert "비교본 없음" not in card


def test_requirement_card_draws_no_later_round_lines(conn):
    # 그 뒤 회차 경고·회색 줄은 그리지 않는다(#1975 판단 29) — 그 뒤 회차는 회차 절의 표식이 말한다.
    r = _req(conn)
    a = _new(conn, "달림", req_id=r)
    _report(conn, a, "점검 회차", {requirement.CHECK_FILE: _check(("q", "기능", "e"))})
    _report(conn, a, "점검 없이 1")
    _report(conn, a, "점검 없이 2")
    _report(conn, a, "조용한 회차", no_change_reason="내부 정리만")
    card = _card(_detail(r))
    assert "이 물음 뒤로 점검 없이 올라간 회차가 2개 있다" not in card
    assert "그 뒤 회차 1개는 받는 사람에게 보이는 변화가 없었다" not in card
    assert '<a href="#req-r">회차 4</a>' in card
    assert "앞 회차 <span" in card                                       # 최근 셋 + 앞 회차 접이
    assert "변화 없음" in card and "물음 1</span>" in card


def test_cap_skipped_round_keeps_its_tag_without_warning(conn):
    # 점검 상한으로 건너뛴 회차는 보이는 것이 바뀐 회차다(이슈 #1819) — 그 사실은 회차 줄 「점검 상한」 표식이 말하고
    # 물음 절의 경고는 그리지 않는다(#1975 판단 29).
    r = _req(conn)
    a = _new(conn, "달림", req_id=r)
    _report(conn, a, "점검 회차", {requirement.CHECK_FILE: _check(("q", "기능", "e"))})
    _report(conn, a, "상한 회차", no_change_reason=f"{requirement.CAP_REASON_PREFIX} 2회 — 이 회차는 점검 없이 올린다")
    card = _card(_detail(r))
    assert "이 물음 뒤로 점검 없이 올라간 회차가 1개 있다" not in card
    assert "보이는 변화가 없었다" not in card
    assert ">점검 상한</span>" in card


def test_requirement_card_broken_check(conn):
    r = _req(conn)
    a = _new(conn, "달림", req_id=r)
    _report(conn, a, "옛 회차", {requirement.CHECK_FILE: _check(("옛 물음", "기능", "e"))})
    rid = _report(conn, a, "깨진 회차", {requirement.CHECK_FILE: b"{nope"})
    html = _detail(r)
    card = _card(html)
    assert "이 회차의 받는 사람 물음을 읽지 못했다" in card
    assert 'title="리포트 묶음의 점검 결과 파일(recipient-check.json)을 읽지 못했다"' in card
    assert f">#{a} 열기</a>" in card and f'href="/issues/{a}/report/{rid}"' in card
    assert "옛 물음" not in card                                         # 옛 회차로 내려가지 않는다
    assert '<span class="w bad">물음 못 읽음</span>' in card


def test_attached_issues_order_and_done_fold(conn):
    r = _req(conn)
    o = _new(conn, "열린 것", req_id=r)
    d = _new(conn, "진행 중", req_id=r)
    tracker.update(conn, d, state="doing")
    h = _new(conn, "보류된 것", req_id=r)
    tracker.update(conn, h, state="hold")
    dones = [_new(conn, f"끝 {n}", req_id=r) for n in range(4)]
    for x in dones:
        tracker.update(conn, x, state="done")
    card = _card(_detail(r))
    assert card.index(f"#{d}</span>") < card.index(f"#{h}</span>") < card.index(f"#{o}</span>")
    assert "열린 3" in card and "완료 <span" in card
    tracker.update(conn, dones[0], state="open")
    card = _card(_detail(r))
    assert "완료 <span" not in card                                      # 3건 이하는 펼친 채


def test_requirement_row_texts(conn):
    r = _req(conn)
    row = _card(_detail(r)).split("</summary>", 1)[0]
    assert "이 이슈가 요건이다 · 단 이슈 0건" in row and ">점검 전</span>" in row
    a = _new(conn, "달림", req_id=r)
    _report(conn, a, "회차", {requirement.CHECK_FILE: _check(("q", "기능", "e"), ("p", "문서", "e"))})
    row = _card(_detail(r)).split("</summary>", 1)[0]
    assert "단 이슈 1건" in row and ">물음 2</span>" in row
    assert ">물음 2</span>" in _row(_detail(a))
    lone = _detail(_new(conn, "외톨이"))
    assert 'data-rel="요건"' not in lone and "rq-chip" not in lone and "id-marks" not in lone


# ── 화면: 달린 이슈의 요건 줄·제안 줄·지정과 달기 ─────────────────────────────────────────────

def test_attached_row_and_forms(conn):
    r = _req(conn)
    a = _new(conn, "달림", req_id=r)
    other = _new(conn, "다른 열린 요건", is_req=1)
    html = _detail(a)
    side = _side(html)
    assert side.index('id="req"') < side.index('id="iset"') and side.count('id="req"') == 1
    row, edit = _row(html), _edit(html)
    assert f'href="/issues/{r}#req"' in row and f'<span class="no">#{r}</span> 디바이스 공유 요건' in row
    assert "요청자 백운학 · 받는 사람 KB WGear 담당 개발자 · 단 이슈 1 · 열린 1 · 받는 사람 점검 아직 없음" in row
    assert "요건 변경 · 해제</span>" in edit and "요건 변경</button>" in edit and "요건 해제</button>" in edit
    assert "이미 달린 후속은 지금 요건에 남는다" in edit
    dl = edit.split(f'<datalist id="rq-open-{a}">', 1)[1].split("</datalist>", 1)[0]
    assert f'value="{other}"' in dl and f'value="{r}"' not in dl         # 지금 요건은 뺀다
    assert 'name="op" value="detach"' in edit and 'name="op" value="attach"' in edit
    assert "요건으로 지정" not in html                                    # 달린 이슈에는 지정·달기가 없다
    for old in _OLD_NAMES:
        assert old not in row + edit, old


def test_attached_row_question_words(conn):
    r = _req(conn)
    a = _new(conn, "달림", req_id=r)
    _report(conn, a, "회차", {requirement.CHECK_FILE: _check(("q", "기능", "e"))})
    row = _row(_detail(a))
    assert ">물음 1</span>" in row and "회차 끝 점검 " in row
    _report(conn, a, "깨짐", {requirement.CHECK_FILE: b"x"})
    assert '<span class="w bad">물음 못 읽음</span>' in _row(_detail(a))


# ── 화면: 점검 기록(이슈 첨부)에서 온 물음(이슈 #1975, 결정 표 specs/2026-11-20-req-card-1975-mockups) ──────────

def _record(conn, iid, data, note=requirement.CHECK_NOTE_BEFORE):
    return issue_file.save(conn, iid, requirement.CHECK_FILE, data, note=note)


def _qsec(card):
    return card.split('<section class="rq-sec" aria-label="받는 사람 물음">', 1)[1].split("</section>", 1)[0]


_DL = "점검 기록 내려받기"


def test_card_from_record_has_no_report_parts(conn):
    r = _req(conn)
    a = _new(conn, "9·10편 재녹화", req_id=r)
    feats = [(f"기능 물음 {n}", "기능", "e") for n in range(1, 8)]
    fid = _record(conn, a, _check(*feats, ("빠진 것", "납품물", "e"), ("오타", "문서", "e")))
    tracker.add_decision(conn, a, title="합격선 승인", body="", options=["가"])
    # 점검 뒤로 리포트가 여럿 올라와도(새 흐름의 정상) 경고도, 리포트 쪽 부품도 없다
    _report(conn, a, "회차 1", {"compare/index.html": b"<html></html>"})
    _report(conn, a, "회차 2")
    card = _card(_detail(r))
    sec = _qsec(card)
    assert "점검 없이 올라간" not in card and "보이는 변화가 없었다" not in card
    assert "바뀐 부분 보기" not in sec and "비교본 없음" not in sec and "/report/" not in sec
    assert (f'<a class="rq-lk" href="/issues/{a}/file/{fid}" download>{ui.icon("download")} {_DL}</a>') in sec
    tip = "합격선을 승인받기 전에 이 판의 계획을 받는 사람 눈으로 읽힌 점검"
    assert (f'<p class="rq-basis"><span class="lab" data-tip="{tip}" title="{tip}">합격선 전 점검</span> '
            f'<span class="t">') in sec
    assert f'<a href="/issues/{a}">#{a}</a> 9·10편 재녹화</p>' in sec          # 제목은 그 이슈의 것(판단 50)
    # 내려받기는 「물음 전문 펼치기」 줄 끝(판단 51)
    assert ('<div class="rq-btns rq-allrow"><button type="button" class="btn sm ghost rq-all" hidden>'
            f'물음 전문 펼치기</button><a class="rq-lk" href="/issues/{a}/file/{fid}" download>') in sec
    assert "rq-split" not in sec and "여섯째부터" not in sec                     # 순서로 가르지 않는다(판단 55)
    assert (f'<span class="why">고칠 만한 것만 합격선 승인 결정에서 묻는다 · '
            f'<a href="/issues/{a}#idec">#{a}</a> 답 기다리는 결정 1</span>') in sec
    assert sec.count("합격선의 할 일로 반영한다") == 2                            # 납품물·문서
    assert card.count('<details class="rq-q">') == 9
    assert 'class="rq-tag">물음' not in card and 'class="rq-tag">점검' not in card  # 회차 줄 표식 없음(판단 60)
    assert "비교본</a>" in card                                                  # 비교본은 회차 줄에서 연다(판단 27)


def test_card_from_record_after_scope(conn):
    r = _req(conn)
    a = _new(conn, "달림", req_id=r)
    _record(conn, a, _check(("f", "기능", "e"), ("d", "문서", "e"), ("p", "납품물", "e")), requirement.CHECK_NOTE_AFTER)
    tracker.add_decision(conn, a, title="상관없는 결정", body="", options=["가"])
    sec = _qsec(_card(_detail(r)))
    assert ">합격선 뒤 점검</span>" in sec and "합격선이 이미 있던 이슈에서 일을 시작하기 전에 받은 점검" in sec
    assert '<span class="why">결정으로 올리지 않는다 — 요건 로그에 한 줄로 남는다</span>' in sec
    assert "#idec" not in sec and "답 기다리는 결정" not in sec                    # 판단 56
    assert sec.count('<span class="why">이 판에서 반영한다</span>') == 2


def test_card_zero_question_record(conn):
    r = _req(conn)
    a = _new(conn, "달림", req_id=r)
    fid = _record(conn, a, b'{"questions": []}')
    html = _detail(r)
    sec = _qsec(_card(html))
    assert '받는 사람 물음 <span class="n">0</span>' in sec
    empty = '<p class="rq-empty">새 물음이 없다 — 같은 요건에서 이미 답한 물음으로 모두 덮였다.</p>'
    assert empty in sec
    assert sec.index('class="rq-basis"') < sec.index(empty) < sec.index(f'/issues/{a}/file/{fid}"')
    assert f'{empty}<div class="rq-btns"><a class="rq-lk" href="/issues/{a}/file/{fid}" download>' in sec
    assert "rq-kind" not in sec and "rq-all" not in sec and "rq-fold" not in sec
    assert '<a href="#req-q">물음 0</a>' in html and ">물음 0</span>" in html     # 판단 59 — 그대로


def test_card_broken_record(conn):
    r = _req(conn)
    a = _new(conn, "달림", req_id=r)
    _record(conn, a, _check(("옛 물음", "기능", "e")))
    fid = _record(conn, a, b"{nope")
    sec = _qsec(_card(_detail(r)))
    assert ('<p class="rq-err" title="이슈 첨부의 점검 기록(recipient-check.json)을 읽지 못했다">'
            f'{ui.icon("warning")} <span>이 점검의 받는 사람 물음을 읽지 못했다</span></p>') in sec
    assert ('<p class="rq-note">점검 기록 파일이 깨졌다. 그 이슈의 세션이 받는 사람 점검을 다시 받아 '
            '<code>req-check record</code> 로 남기면 여기 다시 보인다.</p>') in sec
    assert (f'<div class="rq-btns"><a class="btn sm ghost" href="/issues/{a}">#{a} 열기</a>'
            f'<a class="rq-lk" href="/issues/{a}/file/{fid}" download>') in sec
    assert ">합격선 전 점검</span>" in sec
    assert "옛 물음" not in sec and "/report/" not in sec and "리포트 묶음" not in sec


def test_card_without_any_check_says_new_timing(conn):
    r = _req(conn)
    a = _new(conn, "달림", req_id=r)
    want = ('<p class="rq-empty">아직 점검이 없다. 받는 사람에게 보이는 것을 바꾸는 이슈는 합격선을 승인받기 전에 '
            '일한 세션이 점검을 받는다.</p>')
    assert want in _card(_detail(r))
    _report(conn, a, "회차")                                                     # 회차가 있어도 같은 글(판단 53)
    assert want in _card(_detail(r))


def test_report_source_label_tip(conn):
    r = _req(conn)
    a = _new(conn, "달림", req_id=r)
    _report(conn, a, "회차", {requirement.CHECK_FILE: _check(("q", "기능", "e"))})
    tip = "옛 절차 — 회차 결과물을 리포트 전에 읽힌 점검"
    assert f'<span class="lab" data-tip="{tip}" title="{tip}">회차 끝 점검</span>' in _card(_detail(r))


def test_attached_row_names_the_check_that_asked(conn):
    r = _req(conn)
    a = _new(conn, "달림", req_id=r)
    b = _new(conn, "다른 달림", req_id=r)
    fid = _record(conn, b, _check(("q", "기능", "e"), ("p", "문서", "e")))
    at = ui.esc(ui.fmt_dt(tracker.get_file(conn, b, fid)["created"]))
    for iid in (a, b):
        row = _row(_detail(iid))
        assert ">물음 2</span>" in row and f"합격선 전 점검 {at} #{b}" in row
    _record(conn, b, b'{"questions": []}', requirement.CHECK_NOTE_AFTER)
    row = _row(_detail(a))
    assert ">물음 0</span>" in row and "합격선 뒤 점검 " in row


def test_suggest_line(conn):
    other = _new(conn, "다른 요건", is_req=1)
    top = _new(conn, "뿌리 이슈")
    k1 = _new(conn, "자식 하나", parent_id=top)
    _new(conn, "자식 둘", parent_id=top)
    k3 = _new(conn, "다른 데 달린 자식", parent_id=top)
    requirement.attach(conn, k3, other)
    html = _detail(top)
    side = _side(html)
    line = side.split('class="rq-line"', 1)[1].split("</form>", 1)[0]
    assert side.index('class="rq-line"') < side.index('id="iset"')
    assert "이 이슈에서 이어진 이슈들을 요건 하나로 묶을 수 있다. 계보는 그대로다." in line
    assert "요건으로 지정</button>" in line and 'name="op" value="promote"' in line
    assert "함께 달릴 이슈 <span class=\"n\">2</span>" in line and f'#{k1}</a><span class="tx" title="자식 하나">자식 하나</span>' in line
    assert "다른 데 달린 자식" not in line and "다른 요건에 달린 1건은 그대로 둔다" in line
    assert "confirm(" not in line and "닫기" not in line
    assert "요건으로 지정 · 요건에 달기" not in html
    # 알림 밖 복구 길(판단 14·17) — 제안 줄이 선 뿌리도 「관계 고치기」에 달기가 있다. 지정 단추는 제안 줄 한 벌뿐이다
    entry = _edit(html).split('<details class="rle rq-entry">', 1)[1].split("</details>", 1)[0]
    assert f'{_icon()}<span class="t">요건에 달기</span>' in entry
    assert 'name="op" value="attach"' in entry and 'name="op" value="promote"' not in entry
    assert f'<datalist id="rq-open-l{top}">' in entry and f'<option value="{other}">#{other} 다른 요건</option>' in entry
    assert html.count("요건으로 지정</button>") == 1 and html.count('name="op" value="promote"') == 1


def test_entry_forms_only_without_requirement(conn):
    root = _new(conn, "뿌리")
    mid = _new(conn, "가운데", parent_id=root)
    _new(conn, "손1", parent_id=mid)
    _new(conn, "손2", parent_id=mid)
    req = _new(conn, "열린 요건", is_req=1)
    html = _detail(mid)                                                  # 부모가 있어 제안이 안 뜬다
    assert 'class="rq-line"' not in html and '<details class="ifo rl-ed" id="req">' in html     # `#req` 는 「관계 고치기」로 간다(#20621 답 18)
    lineage = _edit(html)
    assert "요건으로 지정 · 요건에 달기" in lineage
    assert 'name="op" value="promote"' in lineage and 'name="op" value="attach"' in lineage
    assert f'<option value="{req}">#{req} 열린 요건</option>' in lineage


def test_card_links_are_plain_gets(conn):
    """판단 U5 — 카드의 링크는 인자 없는 GET. 열람 기록 인자·비콘이 없다. 요건 접이·요건 줄·제안 줄·지정과 달기."""
    r = _req(conn)
    a = _new(conn, "달림", req_id=r)
    _report(conn, a, "회차", {requirement.CHECK_FILE: _check(("q", "기능", "e")),
                              "compare/index.html": b"<html></html>"})
    top = _new(conn, "뿌리")
    for n in range(2):
        _new(conn, f"자식{n}", parent_id=top)
    loner = _new(conn, "외톨이")
    top_html, r_html, a_html = _detail(top), _detail(r), _detail(a)
    line = _side(top_html).split('class="rq-line"', 1)[1].split("</form>", 1)[0]
    entries = [h.split('<details class="rle rq-entry">', 1)[1].split("</details>", 1)[0]
               for h in (top_html, _detail(loner))]
    assert 'href="/issues/' in line
    for html in (_card(r_html), _row(a_html), line, *entries):
        for href in re.findall(r'href="([^"]+)"', html):
            assert "?" not in href, href
        assert "sendBeacon" not in html and "onclick" not in html


# ── 이스케이프 그물(리뷰 I-2) — 요청자는 메일에서, 물음·근거는 에이전트 JSON 에서 온다. 같은 DOM 에 폼 토큰이 있다 ──

_IMG = '"><img src=x onerror=alert(1)>'
_SCR = '<script>alert(1)</script>'


def _no_raw(html):
    assert "<img" not in html and "<script" not in html


def test_requirement_card_escapes_outside_values(conn):
    r = _new(conn, f"요건 {_SCR}", is_req=1, requester=f"{_IMG} <a@b.c>", recipient=f"받는 {_SCR}")
    a = _new(conn, f"달린 {_IMG}", req_id=r)
    _report(conn, a, f"회차 {_IMG}", {requirement.CHECK_FILE: _check(
        (f"물음 {_IMG}", "기능", f"근거 {_SCR}"), (f"납품 {_SCR}", "납품물", f"근거2 {_IMG}"),
        (f"문서 {_IMG}", "문서", f"근거3 {_SCR}"))})
    _report(conn, a, f"뒤 회차 {_SCR}", no_change_reason=f'이유 {_IMG}')
    card = _card(_detail(r))
    _no_raw(card)
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in card and "&quot;&gt;&lt;img src=x onerror=alert(1)&gt;" in card
    assert f'<span class="v">받는 {ui.esc(_SCR)}</span>' in card                      # 받는 사람(요약 줄)
    assert f'value="받는 {ui.esc(_SCR)}"' in card and f'value="{ui.esc(_IMG)} &lt;a@b.c&gt;"' in card  # 고치기 칸
    assert f'<span title="a@b.c">{ui.esc(_IMG)}</span>' in card                       # 요청자 「이름 <주소>」 갈래
    assert f'물음 {ui.esc(_IMG)}' in card and f'근거 {ui.esc(_SCR)}' in card            # 물음 글·근거
    assert f'근거2 {ui.esc(_IMG)}' in card and f'근거3 {ui.esc(_SCR)}' in card
    assert f'<span class="tx">달린 {ui.esc(_IMG)}</span>' in card                       # 달린 이슈 제목
    assert f'회차 {ui.esc(_IMG)}</p>' in card                                          # 기준 회차 줄의 리포트 제목
    assert f'>뒤 회차 {ui.esc(_SCR)}</a>' in card                                      # 회차 줄의 리포트 제목
    assert f'title="이유 {ui.esc(_IMG)}"' in card                                      # 변화 없음 이유(title)


def test_requester_address_and_plain_branches_escape(conn):
    """`who_name` 의 두 갈래 — 「이름 <주소>」의 주소(title 칸)와 꼴이 아닌 날 글."""
    r = _new(conn, "요건", is_req=1, requester='이름 <"onmouseover=alert(1) x="@y>')
    card = _card(_detail(r))
    assert 'title="&quot;onmouseover=alert(1) x=&quot;@y"' in card and '"onmouseover' not in card
    plain = f"{_SCR} 끝"                                                 # 끝이 `>` 가 아니라 날 글 갈래로 간다
    r2 = _new(conn, "요건2", is_req=1, requester=plain)
    card = _card(_detail(r2))
    _no_raw(card)
    assert f'<span class="v">{ui.esc(plain)}</span>' in card


def test_attached_row_escapes_outside_values(conn):
    plain = '"><img src=x onerror=alert(1) x="'                         # 끝이 `>` 가 아니라 날 글 갈래로 간다
    r = _new(conn, f"요건 {_SCR}", is_req=1, requester=plain, recipient=f"받는 {_SCR}")
    other = _new(conn, f"다른 요건 {_IMG}", is_req=1)
    a = _new(conn, "달림", req_id=r)
    html = _detail(a)
    row, edit = _row(html), _edit(html)
    _no_raw(row)
    _no_raw(edit)
    assert f'</span> 요건 {ui.esc(_SCR)}</span>' in row                                  # 요건 제목
    assert f'요청자 {ui.esc(plain)} · 받는 사람 받는 {ui.esc(_SCR)} · ' in row               # 요청자(날 글 갈래)·받는 사람
    assert f'<option value="{other}">#{other} 다른 요건 {ui.esc(_IMG)}</option>' in edit    # 변경 칸 제안 목록
    r3 = _new(conn, "요건3", is_req=1, requester=f"{_SCR} <a@b.c>")
    row = _row(_detail(_new(conn, "달림3", req_id=r3)))
    _no_raw(row)
    assert f"요청자 {ui.esc(_SCR)} · " in row and "a@b.c" not in row


def test_suggest_line_and_entry_escape_titles(conn):
    _new(conn, f"열린 요건 {_SCR}", is_req=1)
    top = _new(conn, "뿌리")
    _new(conn, f"자식 {_IMG}", parent_id=top)
    _new(conn, f"자식 {_SCR}", parent_id=top)
    html = _detail(top)
    line = _side(html).split('class="rq-line"', 1)[1].split("</form>", 1)[0]
    entry = html.split('<details class="rle rq-entry">', 1)[1].split("</details>", 1)[0]
    _no_raw(line)
    _no_raw(entry)
    assert f">자식 {ui.esc(_IMG)}</span></li>" in line and f">자식 {ui.esc(_SCR)}</span></li>" in line
    assert f'title="자식 {ui.esc(_SCR)}"' in line
    assert f"열린 요건 {ui.esc(_SCR)}</option>" in entry


def _icon():
    return ui.icon("assignment")


def test_rq_toast_after_prg(conn):
    r = _req(conn)
    html = _detail(r, rq="set")
    assert '<div class="toast">요청자·받는 사람을 고쳤다</div>' in html
    assert '<div class="toast">' not in _detail(r, rq="set<script>")
    assert '<div class="toast">' not in _detail(r, rq="bogus.1")


@pytest.mark.parametrize("code,text", [
    ("promote.7", "#5 을 요건으로 지정했다 — 7건 함께 달림"),
    ("demote.3", "요건을 내렸다 — 달린 이슈 3건을 모두 해제했다"),
    ("demote.0", "요건을 내렸다 — 달린 이슈는 없었다"),
    ("attach.9", "#5 을 요건 #9 에 달았다"),
    ("move.9", "#5 을 요건 #9 로 변경했다"),
    ("detach.9", "#5 을 요건 #9 에서 해제했다"),
    ("set", "요청자·받는 사람을 고쳤다"),
    ("same.9", "#5 은 이미 요건 #9 에 달려 있다 — 바뀐 것이 없다"),
    ("move", ""), ("same", ""), ("x", ""), ("set.1.2", ""), ("", ""),
])
def test_toast_text(code, text):
    assert req_card.toast_text(5, code) == text


# ── 처리기: fmt=json · PRG · demote ──────────────────────────────────────────────────

def test_prg_redirects_to_card_with_toast_code(conn):
    top = _new(conn, "뿌리")
    for n in range(2):
        _new(conn, f"자식{n}", parent_id=top)
    code, body, loc = _post(top, op="promote", back="/issues")
    assert (code, body) == (200, "") and loc == f"/issues/{top}?rq=promote.2#req"
    code, _b, loc = _post(top, op="demote", back="/plan")
    assert loc == f"/issues/{top}?back=/plan&rq=demote.2#req"
    assert tracker.get(conn, top)["is_req"] == 0


def test_json_promote_and_undo_demote(conn):
    top = _new(conn, "뿌리", requester="김")
    kids = [_new(conn, f"자식{n}", parent_id=top) for n in range(2)]
    code, j = _json(top, op="promote")
    assert code == 200 and j["ok"] is True and j["attached"] == kids and j["skipped"] == []
    assert j["prev"] == {"req": None, "requester": "김", "recipient": ""}
    assert j["msg"] == f"#{top} 을 요건으로 지정했다 — 2건 함께 달림" and j["undo"] == {"op": "demote"}
    code, j = _json(top, **j["undo"])
    assert code == 200 and j["detached"] == kids and j["undo"] == {"op": "promote", "only": ",".join(map(str, kids))}
    assert tracker.get(conn, top)["is_req"] == 0 and all(tracker.get(conn, k)["req_id"] is None for k in kids)
    # 내리기의 되돌리기 → 원래대로(양 상태 b: 그냥 지정 → 내리기 → 되돌리기)
    code, j = _json(top, **j["undo"])
    assert code == 200 and j["attached"] == kids and j["msg"] == f"#{top} 을 요건으로 지정했다 — 2건 함께 달림"
    assert tracker.get(conn, top)["is_req"] == 1 and all(tracker.get(conn, k)["req_id"] == top for k in kids)


def test_json_demote_undo_restores_exactly_what_was_detached(conn):
    """리뷰 I-1 장면(양 상태 a) — 지정이 c1·c2 를 달고, c2 를 떼고, m 을 손으로 단 뒤 내리기 → 되돌리기는 [c1, m]."""
    top = _new(conn, "뿌리")
    c1 = _new(conn, "후속1", parent_id=top)
    c2 = _new(conn, "후속2", parent_id=top)
    m = _new(conn, "손으로 단 것")
    assert _json(top, op="promote")[1]["attached"] == [c1, c2]
    _json(c2, op="detach")
    _json(m, op="attach", req=str(top))
    code, j = _json(top, op="demote")
    assert code == 200 and j["detached"] == [c1, m] and j["undo"] == {"op": "promote", "only": f"{c1},{m}"}
    assert j["msg"] == "요건을 내렸다 — 달린 이슈 2건을 모두 해제했다"
    code, j = _json(top, **j["undo"])
    assert code == 200 and j["attached"] == [c1, m] and j["skipped"] == [] and j["undo"] == {"op": "demote"}
    assert [r["id"] for r in conn.execute("SELECT id FROM issue WHERE req_id=? ORDER BY id", (top,))] == [c1, m]
    assert tracker.get(conn, c2)["req_id"] is None


def test_json_demote_undo_with_nothing_detached(conn):
    r = _new(conn, "빈 요건", is_req=1)
    kid = _new(conn, "후속", parent_id=r, inherit_req=False)
    code, j = _json(r, op="demote")
    assert code == 200 and j["undo"] == {"op": "promote", "only": "-"}               # 빈 값은 폼 파서가 버린다
    code, j = _json(r, **j["undo"])
    assert code == 200 and j["attached"] == [] and tracker.get(conn, kid)["req_id"] is None


def test_json_demote_count_matches_card(conn):
    r = _new(conn, "요건", is_req=1)
    a = _new(conn, "달림", req_id=r)
    idea = tracker.create(conn, "조각", kind="idea", req_id=r)
    assert "이슈 1</a>" in _card(_detail(r))
    code, j = _json(r, op="demote")
    assert j["msg"] == "요건을 내렸다 — 달린 이슈 1건을 모두 해제했다" and j["detached"] == sorted([a, idea])
    _json(r, **j["undo"])
    assert tracker.get(conn, idea)["req_id"] == r and tracker.get(conn, a)["req_id"] == r


def test_promote_only_refuses_malformed(conn):
    top = _new(conn, "뿌리")
    code, j = _json(top, op="promote", only="2;4")
    assert code == 400 and "only" in j["error"] and tracker.get(conn, top)["is_req"] == 0


def test_demote_fold_prg_without_js(conn):
    """양 상태 c — 카드 「요건 내리기」 접이 폼은 JS 없이 PRG 로 돈다(fmt 없음)."""
    top = _new(conn, "뿌리")
    kids = [_new(conn, f"자식{n}", parent_id=top) for n in range(2)]
    _post(top, op="promote")
    card = _card(_detail(top))
    fold = card.split("<summary>요건 내리기</summary>", 1)[1].split("</details>", 1)[0]
    assert 'data-rq action="/issues/' in fold and 'name="op" value="demote"' in fold and 'name="fmt"' not in fold
    code, body, loc = _post(top, op="demote", token=TOK, back="")
    assert (code, body) == (200, "") and loc == f"/issues/{top}?rq=demote.2#req"
    assert tracker.get(conn, top)["is_req"] == 0 and all(tracker.get(conn, k)["req_id"] is None for k in kids)
    assert '<div class="toast">요건을 내렸다 — 달린 이슈 2건을 모두 해제했다</div>' in _detail(top, rq="demote.2")


def test_attach_same_requirement_says_nothing_changed(conn):
    r = _new(conn, "요건", is_req=1)
    a = _new(conn, "달림", req_id=r)
    code, j = _json(a, op="attach", req=str(r))
    assert code == 200 and j["undo"] is None and j["msg"] == f"#{a} 은 이미 요건 #{r} 에 달려 있다 — 바뀐 것이 없다"
    _code, _b, loc = _post(a, op="attach", req=str(r))
    assert loc == f"/issues/{a}?rq=same.{r}#req"


def test_json_detach_and_undo(conn):
    r = _new(conn, "요건", is_req=1)
    a = _new(conn, "달림", req_id=r)
    code, j = _json(a, op="detach")
    assert code == 200 and j["prev"]["req"] == r and j["msg"] == f"#{a} 을 요건 #{r} 에서 해제했다"
    assert j["undo"] == {"op": "attach", "req": str(r)}
    code, j = _json(a, **j["undo"])
    assert code == 200 and tracker.get(conn, a)["req_id"] == r and j["msg"] == f"#{a} 을 요건 #{r} 에 달았다"
    assert j["req"] == r and j["undo"] == {"op": "detach"}


def test_json_move_and_undo(conn):
    r1 = _new(conn, "요건1", is_req=1)
    r2 = _new(conn, "요건2", is_req=1)
    a = _new(conn, "달림", req_id=r1)
    code, j = _json(a, op="attach", req=f"#{r2}")
    assert code == 200 and j["msg"] == f"#{a} 을 요건 #{r2} 로 변경했다" and j["undo"] == {"op": "attach", "req": str(r1)}
    _json(a, **j["undo"])
    assert tracker.get(conn, a)["req_id"] == r1


def test_json_set_and_undo_clears(conn):
    r = _new(conn, "요건", is_req=1, requester="옛 요청자")
    code, j = _json(r, op="set", set=["requester", "recipient"], requester="새 요청자", recipient="받는 이")
    assert code == 200 and j["msg"] == "요청자·받는 사람을 고쳤다"
    assert j["prev"] == {"req": None, "requester": "옛 요청자", "recipient": ""}
    assert j["undo"] == {"op": "set", "requester": "옛 요청자", "recipient": "-"}
    _json(r, **j["undo"])
    row = tracker.get(conn, r)
    assert (row["requester"], row["recipient"]) == ("옛 요청자", "")


def test_set_named_blank_field_clears(conn):
    """화면 폼은 칸 이름을 `set` 으로 싣는다 — 칸을 지우고 저장하면 비워진다(브라우저는 빈 칸을 안 보낸다)."""
    r = _new(conn, "요건", is_req=1, requester="가", recipient="나")
    _post(r, op="set", set=["requester", "recipient"], recipient="나")
    row = tracker.get(conn, r)
    assert (row["requester"], row["recipient"]) == ("", "나")
    _post(r, op="set", requester="다")                                   # 옛 CLI 꼴 — 온 칸만
    row = tracker.get(conn, r)
    assert (row["requester"], row["recipient"]) == ("다", "나")


def test_json_refusals(conn):
    plain = _new(conn)
    code, j = _json(plain, op="demote")
    assert code == 400 and j == {"ok": False, "error": f"#{plain} 은 요건이 아니다 — 내릴 것이 없다"}
    code, j = _json(plain, op="attach", req="abc")
    assert code == 400 and j["ok"] is False and j["error"]
    code, j = _json(999999, op="promote")
    assert code == 404 and j["ok"] is False


def test_demote_refusal_page_without_json(conn):
    plain = _new(conn)
    code, body, loc = _post(plain, op="demote")
    assert code == 400 and loc == "" and "요건이 아니다" in body


def test_demote_over_http_logs_web(conn, token_console):
    r = _new(conn, "요건", is_req=1)
    a = _new(conn, "달림", req_id=r)
    code, loc, _b = token_console.post(f"/issues/{r}/req", {"op": "demote"}, token="tok")
    assert code == 302 and loc == f"/issues/{r}?rq=demote.1#req"
    assert tracker.get(conn, a)["req_id"] is None
    line = [x for x in tracker.logs(conn, r) if x["text"].startswith("[요건] 요건에서 내림")][0]
    assert line["src_kind"] == "web"


def test_json_over_http(conn, token_console):
    r = _new(conn, "요건", is_req=1)
    a = _new(conn, "달림", req_id=r)
    code, _h, body = token_console.request(
        "POST", f"/issues/{a}/req", {"Content-Type": "application/x-www-form-urlencoded"},
        body=urlencode({"token": "tok", "op": "detach", "fmt": "json"}).encode())
    assert code == 200 and json.loads(body)["undo"] == {"op": "attach", "req": str(r)}


@pytest.fixture
def token_console(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    from helpers import LiveConsole
    with LiveConsole() as lc:
        yield lc


def test_digest_link_needs_header_token(conn, token_console):
    """구현자 몫 「묶어 읽기 링크」 — 브라우저 GET(헤더 토큰 없음)은 403 이라 카드는 링크 대신 CLI 이름을 둔다."""
    r = _new(conn, "요건", is_req=1)
    code, _h, _b = token_console.request("GET", f"/api/issues/{r}/req-digest", {})
    assert code == 403
    code, _h, _b = token_console.request("GET", f"/api/issues/{r}/req-digest", {"X-Watchdog-Token": "tok"})
    assert code == 200
    card = _card(_detail(r))
    assert "/api/issues/" not in card and f"<code>req-digest {r}</code>" in card


# ── web/req_card.js 되돌리기 — node 위에서 가짜 DOM·fetch 로 실제로 돌린다(test_decide_js.py 와 같은 방식) ──

_JS_HARNESS = r"""
var listeners = {}, toasts = [], posts = [], replies = REPLIES.slice();
global.window = global;
global.location = {pathname: '/issues/7', search: ''};
global.document = {
  addEventListener: function(t, f){ (listeners[t] = listeners[t] || []).push(f); },
  querySelectorAll: function(){ return []; }, querySelector: function(){ return null; }
};
global.nxToast = function(text, undo){ toasts.push({text: text, undo: undo}); };
global.FormData = function(form){ this.p = form._fields.slice(); };
FormData.prototype.set = function(k, v){ this.p = this.p.filter(function(x){ return x[0] !== k; }); this.p.push([k, v]); };
FormData.prototype[Symbol.iterator] = function(){ return this.p[Symbol.iterator](); };
global.fetch = function(url, opt){
  if (!opt || opt.method !== 'POST') return Promise.resolve({ok: false, status: 500});   // refresh() — 못 받으면 그대로
  posts.push(String(opt.body));
  var r = replies.shift();
  return Promise.resolve({json: function(){ return Promise.resolve(r); }});
};
eval(SRC);
var form = {action: '/issues/7/req', dataset: {}, _fields: [['token', 'tok'], ['back', '/issues'], ['op', 'demote']],
            elements: {token: {value: 'tok'}, back: {value: '/issues'}},
            matches: function(s){ return s === 'form[data-rq]'; }, submit: function(){ posts.push('NATIVE'); }};
listeners.submit[0]({target: form, preventDefault: function(){}});
function tick(n, then){ if (n <= 0) return then(); setTimeout(function(){ tick(n - 1, then); }, 0); }
tick(5, function(){
  toasts[0].undo();
  tick(5, function(){ console.log(JSON.stringify({posts: posts, toasts: toasts.map(function(t){ return t.text; })})); });
});
"""


def _run_req_js(replies):
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — req_card.js 동작 검사를 건너뛴다")
    js = f"var SRC = {json.dumps(ui.REQ_CARD_JS)}; var REPLIES = {json.dumps(replies, ensure_ascii=False)};" + _JS_HARNESS
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_js_demote_undo_sends_only():
    """양 상태 c — 알림의 「되돌리기」는 서버가 준 `undo` 칸(뗀 번호 `only` 포함)을 그대로 보낸다."""
    got = _run_req_js([
        {"ok": True, "msg": "요건을 내렸다 — 달린 이슈 2건을 모두 해제했다", "undo": {"op": "promote", "only": "2,4"}},
        {"ok": True, "msg": "#7 을 요건으로 지정했다 — 2건 함께 달림", "undo": {"op": "demote"}}])
    first, undo = (parse_qs(b) for b in got["posts"])
    assert first["op"] == ["demote"] and first["fmt"] == ["json"]
    assert undo == {"token": ["tok"], "back": ["/issues"], "fmt": ["json"], "op": ["promote"], "only": ["2,4"]}
    assert got["toasts"] == ["요건을 내렸다 — 달린 이슈 2건을 모두 해제했다",
                             "되돌렸다 — #7 을 요건으로 지정했다 — 2건 함께 달림"]


def test_js_refused_undo_shows_server_reason():
    got = _run_req_js([
        {"ok": True, "msg": "요건을 내렸다 — 달린 이슈 1건을 모두 해제했다", "undo": {"op": "promote", "only": "2"}},
        {"ok": False, "error": "#7 은 요건 #3 에 달려 있다 — 올리려면 먼저 떼라"}])
    assert got["toasts"][-1] == "되돌리지 못했다 — #7 은 요건 #3 에 달려 있다 — 올리려면 먼저 떼라"
    assert "NATIVE" not in got["posts"]


def test_json_undo_skipped_numbers_show_in_toast(conn):
    """되돌리기가 번호를 건너뛰면 알림에 그 번호가 보인다(Task 14 재리뷰 Minor 1)."""
    top = _new(conn, "뿌리")
    c1 = _new(conn, "후속1", parent_id=top)
    other = _new(conn, "다른 요건")
    _json(other, op="promote")
    _json(top, op="promote")
    code, j = _json(top, op="demote")
    _json(c1, op="attach", req=str(other))
    code, j = _json(top, **j["undo"])
    assert code == 200 and j["skipped"] == [c1]
    assert j["msg"].endswith(f"· 못 단 이슈 #{c1}")


def test_suggest_candidates_ellipsis_inside_card():
    """제안 줄 후보 행은 카드 폭 안에서 말줄임한다(이슈 #1559) — 접이가 flex 항목이라 min-width:0 이 빠지면 긴 제목
    한 줄 폭까지 늘어 카드 밖으로 나가고, 말줄임은 flex 컨테이너(li)가 아니라 제목 칸(.tx)에 있어야 먹는다."""
    import pathlib
    css = (pathlib.Path(__file__).resolve().parent.parent / "web" / "shell.css").read_text(encoding="utf-8")
    assert ".rq-cands{flex-basis:100%;min-width:0}" in css
    rule = css.split(".rq-cands li .tx{", 1)[1].split("}", 1)[0]
    for decl in ("min-width:0", "overflow:hidden", "white-space:nowrap", "text-overflow:ellipsis"):
        assert decl in rule
