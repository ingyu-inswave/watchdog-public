"""이슈 상세 새 꼴의 작은 사실(이슈 #20621 판 3 결정 16·17) — 리포트의 확인 수·내 할 일(`issue_face.report_facts`),
닫힌 이슈의 결과 한 문장(`issue_face.result_line`), 리포트 행(`issue_report_view.render_row`)과 머리 줄의 `p.nx-res`."""
import re

import pytest

import issue_face
import issue_report
import issue_report_view
import tracker


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _page(sumline="", pad=0):
    line = f'<div class="sumline">{sumline}</div>' if sumline else ""
    return ("<html><body>" + " " * pad + line + "</body></html>").encode()


def _rep(conn, iid, data, title="판", verdict="", todos=()):
    rid = tracker.add_report(conn, iid, title, len(data), verdict=verdict, todos=todos)
    issue_report._write_report(iid, rid, data)
    return rid


def _facts(conn, iid, **kw):
    return issue_face.report_facts(conn, iid, tracker.reports_for(conn, iid), **kw)


# 실제 리포트의 줄은 확인 칸 그림(`span.pv-cells`)을 품는다 — 태그를 떼고 읽는다
_ALL = ('커밋까지 · 확인됨 6/6 <span class="pv-cells" role="img" aria-label="요청 6개 가운데 확인됨 6개">'
        '<i class="cell c-ok on"></i></span> · 확인 못 한 것 0')


def test_sumline_shapes(conn):
    iid = tracker.create(conn, "이슈", size="M")
    a = _rep(conn, iid, _page(_ALL))
    assert _facts(conn, iid)[a] == {"ok": 6, "n": 6, "un": 0, "todo": 0, "first": None}
    b = _rep(conn, iid, _page("커밋까지 · 확인됨 7/8 · 엇갈림 1 · 확인 못 한 것 2"))
    assert _facts(conn, iid)[b] == {"ok": 7, "n": 8, "un": 2, "todo": 0, "first": None}
    c = _rep(conn, iid, _page())                       # 줄이 없다
    assert _facts(conn, iid)[c]["ok"] is None
    d = _rep(conn, iid, _page("커밋까지 · 손글씨"))        # 글이 다르다
    assert _facts(conn, iid)[d]["ok"] is None


def test_only_the_top_report_is_read(conn):
    iid = tracker.create(conn, "이슈", size="M")
    old = _rep(conn, iid, _page(_ALL))
    new = _rep(conn, iid, _page(_ALL))
    got = _facts(conn, iid)
    assert got[new]["ok"] == 6 and got[old]["ok"] is None
    assert _facts(conn, iid, read=2)[old]["ok"] == 6


def test_line_past_64k_is_not_read(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = _rep(conn, iid, _page(_ALL, pad=65536))
    assert _facts(conn, iid)[rid]["ok"] is None


def test_missing_file_still_gives_a_row(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.add_report(conn, iid, "파일 없음", 10)
    assert _facts(conn, iid)[rid] == {"ok": None, "n": None, "un": None, "todo": 0, "first": None}


def test_done_todos_are_not_counted(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = _rep(conn, iid, _page(_ALL), todos=[("확인", "눈으로 본다"), ("배포", "올린다"), ("메일", "보낸다")])
    ids = [r["id"] for r in tracker.report_todos(conn, rid)]
    tracker.todo_done(conn, ids[0])
    got = _facts(conn, iid)[rid]
    assert got["todo"] == 2 and got["first"] == ids[1]


def test_report_row_says_verdict_confirm_and_todo(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = _rep(conn, iid, _page(_ALL), title="판 1 <b>", verdict="화면마다 <찾기>", todos=[("확인", "본다")])
    rep = tracker.reports_for(conn, iid)[0]
    tid = tracker.report_todos(conn, rid)[0]["id"]
    html = issue_report_view.render_row("tok", iid, rep, facts=_facts(conn, iid)[rid])
    assert "판 1 &lt;b&gt;" in html and "화면마다 &lt;찾기&gt;" in html
    assert re.search(r'class="rp-ck ok">.*?check_circle.*?확인됨 6/6</span>', html)
    assert "확인 못 한 것" not in html
    assert f'href="/todos?at=todo-{tid}"' in html and "내 할 일 1" in html
    detail = re.search(r'<div class="row-detail">(.*?)</div>', html).group(1)
    assert "B" not in re.sub(r"<[^>]+>", "", detail), "용량은 행이 아니라 ⋯ 안이다"
    menu = re.search(r'<details class="rowmenu">.*?</details>', html, re.S).group(0)
    assert re.search(r"내려받기 · \d+B</a>", menu)


def test_report_row_with_unconfirmed_and_without_facts(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = _rep(conn, iid, _page("확인됨 7/8 · 확인 못 한 것 1"))
    rep = tracker.reports_for(conn, iid)[0]
    html = issue_report_view.render_row("tok", iid, rep, facts=_facts(conn, iid)[rid])
    assert re.search(r'class="rp-ck warn">.*?priority_high.*?확인됨 7/8 · 확인 못 한 것 1</span>', html)
    bare = issue_report_view.render_row("tok", iid, rep)
    assert "확인됨" not in bare and "내 할 일" not in bare and "rp-v" not in bare


def _close(conn, iid, kind):
    tracker.update(conn, iid, state="done", end_kind=kind)


def _line(conn, iid):
    return issue_face.result_line(conn, tracker.get(conn, iid))


def test_result_line_order(conn):
    iid = tracker.create(conn, "이슈", size="M")
    _close(conn, iid, "완료")
    assert _line(conn, iid) == "", "아무것도 없으면 빈 글"
    _rep(conn, iid, _page(), verdict="판정 문장")
    assert _line(conn, iid) == "판정 문장"
    tracker.add_log(conn, iid, "[인계] 후속으로 넘김")
    assert _line(conn, iid) == "후속으로 넘김"
    tracker.add_log(conn, iid, "[절단] 여기서 끊음")
    assert _line(conn, iid) == "여기서 끊음", "인계·절단 가운데 늦은 것"
    tracker.add_log(conn, iid, "[완료] 작은 고침을 끝냈다\n둘째 줄")
    tracker.add_log(conn, iid, "[인계] 완료 뒤의 인계")
    assert _line(conn, iid) == "작은 고침을 끝냈다"


def test_result_line_prefers_the_end_kind_tag(conn):
    iid = tracker.create(conn, "이슈", size="M")
    tracker.add_log(conn, iid, "[완료] 전에 완료로 닫혔다")
    tracker.add_log(conn, iid, "[절단] 이번엔 절단")
    tracker.add_log(conn, iid, "[완료] 뒤에 적힌 옛 말")
    _close(conn, iid, "절단")
    assert _line(conn, iid) == "이번엔 절단"


def test_open_issue_has_no_result_line(conn):
    iid = tracker.create(conn, "이슈", size="M")
    tracker.add_log(conn, iid, "[완료] 옛 말")
    assert _line(conn, iid) == ""


def test_result_line_is_cut(conn):
    iid = tracker.create(conn, "이슈", size="M")
    tracker.add_log(conn, iid, "[완료]   " + "가" * 500)
    _close(conn, iid, "완료")
    got = _line(conn, iid)
    assert len(got) <= 201 and got.endswith("…") and not got.startswith(" ")
