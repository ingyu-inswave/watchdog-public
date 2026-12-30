"""할 일 한 화면(`/todos`, 이슈 #2145)의 골격 — 갈래 띠·리포트 할 일·내 차례 이슈·끝낸 할 일 접이·조각 자리 둘.

`LiveConsole` 없이 `todos.render_page` 를 직접 부른다(라이브 길은 tests/test_human_todo.py)."""
import datetime
import html as _html
import json
import re

import pytest

import issue_report
import defaults
import todos
import todos_model
import tracker
import ui


def _report(nexts, verdict="판정 한 문장"):
    meta = '<meta name="dr-verdict" content="%s">' % _html.escape(verdict, quote=True)
    meta += '<meta name="dr-next" content="%s">' % _html.escape(
        json.dumps([list(p) for p in nexts], ensure_ascii=False), quote=True)
    return ('<!doctype html><html><head><meta name="generator" content="diff-report">'
            + meta + '</head><body>본문</body></html>').encode("utf-8")


def _mk(conn, title, **kw):
    tracker.set_src("web", "t")
    try:
        return tracker.create(conn, title, size=kw.pop("size", "M"), **kw)
    finally:
        tracker.clear_src()


def _set_created(conn, tid, iso):
    conn.execute("UPDATE human_todo SET created=? WHERE id=?", (iso, tid))
    conn.commit()


def _todo_ids(conn):
    return [r["id"] for r in tracker.open_todos(conn)]


def _rows(page):
    """행 뿌리 `<div class="rp-row rp-2 td-row" …>`(공용 행 → 판 부품, 이슈 #2308) 의 여는 태그들(순서대로)."""
    return re.findall(r'<div class="rp-row rp-2 td-row"[^>]*>', page)


def _row_html(page, key):
    """data-key 가 key 인 행 하나의 HTML(다음 행 앞까지)."""
    at = page.index(f'data-key="{key}"')
    start = page.rindex("<div", 0, at)
    ends = [i for i in (page.find('<div class="rp-row rp-2 td-row"', at), page.find("<script", at)) if i >= 0]
    return page[start:min(ends) if ends else len(page)]


def test_page_order_and_ids(conn):
    iid = _mk(conn, "할 일 이슈")
    tracker.add_todos(conn, iid, 1, [("", "보낼 것")])
    _mk(conn, "내가 함", owner="me")
    _mk(conn, "가나은행 현장", owner="me", tags="기술지원")
    page = todos.render_page("tok")
    marks = ['class="td-band"', "part=top", 'id="td-own"', 'id="td-todo"', "part=rep", 'id="td-mine"']
    at = [page.index(m) for m in marks]
    assert at == sorted(at), dict(zip(marks, at))
    assert '<div class="td-band" role="navigation" aria-label="갈래" data-k=' in page
    assert 'data-frag="/todos/next?part=top"' in page and 'data-frag="/todos/next?part=rep"' in page
    assert "기준 · " in page and 'href="/todos">새로 읽기</a>' in page


def test_todo_rows_grouped_and_actions(conn):
    a = _mk(conn, "이슈 A")
    b = _mk(conn, "이슈 B")
    tracker.add_todos(conn, a, 1, [("", "A 첫째")])
    tracker.add_todos(conn, b, 1, [("", "B 하나")])
    tracker.add_todos(conn, a, 1, [("", "A 둘째")])
    ta1, tb, ta2 = _todo_ids(conn)
    _set_created(conn, ta1, "2026-11-20T09:00:00")
    _set_created(conn, tb, "2026-11-21T09:00:00")
    _set_created(conn, ta2, "2026-11-22T09:00:00")
    page = todos.render_page("tok", now=datetime.datetime(2026, 11, 27, 9, 0, 0))
    keys = [re.search(r'data-key="([^"]+)"', r).group(1) for r in _rows(page) if 'data-kind="todo"' in r]
    assert keys == [f"todo-{ta1}", f"todo-{ta2}", f"todo-{tb}"]
    for tid in (ta1, ta2, tb):
        row = _row_html(page, f"todo-{tid}")
        assert 'action="/todos/done"' in row and 'data-sw="done"' in row
        assert 'data-swipe-l="done"' in row and 'name="back" value="todos"' in row
        assert f'name="id" value="{tid}"' in row
        assert "data-nav-item" in row
    assert "7일째" in _row_html(page, f"todo-{ta1}")
    assert 'title="할 일이 생긴 때 11-20 09:00"' in _row_html(page, f"todo-{ta1}")


def test_row_deleted_issue_and_report(conn):
    iid = _mk(conn, "곧 지울 이슈")
    rid = issue_report.save(conn, iid, "리포트", _report([["메일", "보내기"]]))
    page = todos.render_page("tok")
    assert f'/issues/{iid}/report/{rid}"' in page             # 리포트가 있으면 [리포트]
    tracker.delete_report(conn, iid, rid)
    tracker.delete(conn, iid)
    page = todos.render_page("tok")
    tid = _todo_ids(conn)[0]
    row = _row_html(page, f"todo-{tid}")
    assert "(지워진 이슈)" in row
    assert "/report/" not in row
    assert f'href="/issues/{iid}?back=/todos"' not in row      # 없는 이슈로 보내는 링크는 없다
    assert "<b>메일</b> 보내기" in row and ">주소 없음</span>" in row and 'class="td-np"' not in row   # 표지 대신 꼬리 낱말


def test_linkify_escapes_then_links():
    out = todos.linkify(ui.esc('<b> https://x.y/a). /merge 보기 /team #12 #99'), known_ids={12})
    assert "&lt;b&gt;" in out and "<b>" not in out
    assert '<a href="https://x.y/a" target="_blank" rel="noopener">https://x.y/a</a>)' in out
    assert '<a href="/merge">/merge</a> 보기' in out
    assert "/team" in out and 'href="/team"' not in out
    assert '<a href="/issues/12?back=/todos">#12</a>' in out
    assert "#99" in out and "/issues/99" not in out        # 없는 이슈는 글자로 남는다


def test_linkify_issue_number_with_particle():
    """번호 뒤에 조사가 붙어도(`#12에서`) 링크다 — 숫자가 더 이어지면(`#123` 의 `#12`) 아니다."""
    out = todos.linkify(ui.esc("#12에서 보고 #12. 끝 #123"), known_ids={12})
    assert out.count('<a href="/issues/12?back=/todos">#12</a>') == 2
    assert '<a href="/issues/12?back=/todos">#12</a>에서' in out and "#123" in out and "/issues/123" not in out


def test_mine_fold_line_shows_zero_counts(conn):
    """접는 줄은 보류·맡길 거리가 0 이어도 둘 다 선다(시안 index.html 의 내 차례 묶음 끝 줄). 맡길 거리 수는 위 조각이 와야 선다(이슈 #20619)."""
    _mk(conn, "가나은행 현장", owner="me", tags="기술지원")
    page = todos.render_page("tok")
    foot = page[page.index('id="td-mine"'):]
    foot = foot[foot.index('class="td-gfoot"'):]
    assert '보류 <span class="num">0</span>건' in foot and '<a data-give href="/delegate">맡길 거리</a>' in foot


@pytest.mark.parametrize("digits", [10, 19, 5000])
def test_linkify_too_long_number_stays_text(digits):
    """이슈 번호일 수 없는 긴 숫자는 글자로 남고 옆 번호는 링크다(이슈 #20732)."""
    big = "#" + "9" * digits
    out = todos.linkify(f"{big} 와 #12", known_ids={12})
    assert out.startswith(big + " 와 <a ") and out.count("<a ") == 1


def test_linkify_trailing_punct_and_quotes():
    out = todos.linkify(ui.esc('「https://a.b/c」, https://a.b/d。 "https://a.b/e" https://a.b/f, /issues/3.'))
    assert 'href="https://a.b/c"' in out and 'https://a.b/c</a>」' in out
    assert 'https://a.b/d</a>。' in out
    assert 'href="https://a.b/e"' in out and 'https://a.b/e</a>&quot;' in out
    assert 'https://a.b/f</a>,' in out
    assert '<a href="/issues/3">/issues/3</a>.' in out
    assert todos.linkify(ui.esc("<script>x</script> & /mergex")) == "&lt;script&gt;x&lt;/script&gt; &amp; /mergex"


def test_mine_rows_buttons(conn):
    dispose = _mk(conn, "위임 대기", tags=tracker.DISPOSE_HOLD_TAG)
    nolaunch = _mk(conn, "사람이 띄울", tags=tracker.NO_LAUNCH_TAG, owner="claude")
    me = _mk(conn, "내가 할 이슈", owner="me", tags="기술지원")    # 기술지원 아닌 「내가 함」은 걷힌다(#20152)
    page = todos.render_page("tok")
    row = _row_html(page, f"mine-{dispose}")
    # 이슈로 가는 「열기」로 서고, 위 조각이 맡길 거리에 선 이슈라고 하면 스크립트가 맡길 거리의 그 행 하나로 바꾼다(이슈 #20619)
    assert "<b>판정할 차례</b>" in row and f'data-nav-main href="/issues/{dispose}?back=/todos"' in row and " 열기</a>" in row
    assert f'data-give-href="/delegate?q={dispose}" data-give-word="맡길 거리"' in row
    assert "위임 처분 요약 대기" in row                       # 펼침에 사유 원문
    row = _row_html(page, f"mine-{nolaunch}")
    assert f'href="/issues/{nolaunch}?back=/todos#launch"' in row and "data-give-href" not in row
    row = _row_html(page, f"mine-{me}")
    assert f'data-nav-main href="/issues/{me}?back=/todos"' in row and "#launch" not in row     # 이슈 칸과 같은 돌아올 자리
    keys = [re.search(r'data-key="([^"]+)"', r).group(1) for r in _rows(page) if 'data-kind="mine"' in r]
    assert keys == [f"mine-{dispose}", f"mine-{nolaunch}", f"mine-{me}"]


def test_the_page_never_collects_the_flow(conn, monkeypatch):
    """골격은 작업 흐름을 모으지 않는다(이슈 #20619) — 부하가 높을 때 첫 화면이 1초 가까이 늦었다. 흐름이 있어야 아는 것은 위 조각이 낸다."""
    import flow
    calls = []
    monkeypatch.setattr(flow, "collect", lambda *a, **k: calls.append(1) or 1 / 0)
    _mk(conn, "위임 대기", tags=tracker.DISPOSE_HOLD_TAG)
    _mk(conn, "맡길 것", owner="claude")
    page = todos.render_page("tok")
    assert calls == [] and 'id="td-mine"' in page and "&quot;failed&quot;" not in page


def test_band_zero_and_folded():
    counts = {"ask": 1, "fail": 0, "stall": 0, "acct": 0, "own": 0, "todo": 2, "rep": 3, "mine": 0}
    folded = {"old_n": 5, "hold_n": 6, "deferred": [{"id": 77, "iid": 1745, "title": "1단계 분류 검토"}]}
    band = todos.band_html(counts, folded)
    assert band.startswith('<div class="td-band" role="navigation" aria-label="갈래" data-k=')
    assert "<nav" not in band        # 셸의 `nav` 규칙(하단 탭)과 sheet.js 의 하단 탭 잡기를 피한다
    chips = re.findall(r'href="#td-(\w+)"', band)
    assert chips == ["ask", "todo", "rep"]
    zero = band[band.index("0건"):]
    zero = zero[:zero.index("</li>")]
    for name in ("머지 실패", "멈춤", "계정", "내 차례 이슈"):
        assert name in zero
    assert "답 기다림" not in zero
    assert 'href="/issues?view=made&amp;state=hold"' in band
    assert re.search(r'<a data-give href="/delegate"[^>]*>맡길 거리</a>', band) and "미정" not in band     # 수는 위 조각이 채운다
    assert 'href="/decisions?d=77"' in band
    assert re.search(r'<a data-old href="#td-todo-old"[^>]*>접은 할 일 <span class="num">5</span></a>', band)
    assert "data-pending" not in band


def test_band_unknown_and_pending():
    band = todos.band_html({"todo": 0, "mine": 2, "ask": None}, {"hold_n": 0, "deferred": []})
    assert "답 기다림 세는 중" in band
    assert "data-pending" in band and "불러오는 중" in band       # 아직 안 온 넷(머지 실패·멈춤·계정·안 본 리포트)
    assert '접어 둠 <a data-give' in band                          # 맡길 거리 수를 모르니 링크만 선다 — 0 이면 스크립트가 걷는다
    assert "접어 둠" not in todos.band_html({"todo": 0, "mine": todos._FAILED}, None)


def test_done_section_has_undone(conn):
    iid = _mk(conn, "이슈")
    tracker.add_todos(conn, iid, 1, [("", "끝낸 일")])
    tid = _todo_ids(conn)[0]
    tracker.todo_done(conn, tid)
    page = todos.render_page("tok")
    done = page[page.index('id="td-done"'):]
    assert "끝낸 할 일 — 최근 1건" in done
    assert 'action="/todos/undone"' in done and f'name="id" value="{tid}"' in done
    assert 'name="back" value="todos"' in done and "되살리기" in done
    assert page.index('id="td-done"') < page.index("part=rep")      # 리포트 할 일 묶음 끝


def test_issue_group_done_all(conn):
    a = _mk(conn, "둘 달린 이슈")
    b = _mk(conn, "하나 달린 이슈")
    tracker.add_todos(conn, a, 1, [("", "첫째"), ("", "둘째")])
    tracker.add_todos(conn, b, 1, [("", "외톨이")])
    t1, t2, t3 = _todo_ids(conn)
    page = todos.render_page("tok")
    first = _row_html(page, f"todo-{t1}")
    more = first[first.index('class="rp-acts"'):]                  # 판의 줄(이슈 #2308 — 옛 펼침에서 옮겼다)
    assert "이 이슈 할 일 <span data-wd-n>2</span>건 모두 했다" in more      # 수는 필터가 숨긴 행을 뺄 때 바뀌는 자리(#20485 I2)
    form = more[more.index("<form"):more.index("</form>")]
    assert 'action="/todos/done"' in form
    assert f'name="id" value="{t1}"' in form and f'name="id" value="{t2}"' in form
    assert 'name="back" value="todos"' in form
    # 숨은 행의 id 는 제출에서 빠진다 — 각 id 가 자기 행의 열쇠를 달고, 폼은 `data-wd-bulk`(web/rowfind.js)
    assert f'name="id" value="{t1}" data-wd-for="todo-{t1}"' in form and f'name="id" value="{t2}" data-wd-for="todo-{t2}"' in form
    assert "data-wd-bulk" in more[more.index("<form"):more.index(">", more.index("<form"))]
    assert "모두 했다" not in _row_html(page, f"todo-{t2}")
    assert "모두 했다" not in _row_html(page, f"todo-{t3}")


def test_skeleton_section_failure_isolated(conn, monkeypatch):
    iid = _mk(conn, "이슈")
    tracker.add_todos(conn, iid, 1, [("", "남은 일")])

    def boom(*a, **k):
        raise RuntimeError("내 차례 조회 실패")
    monkeypatch.setattr(todos_model, "mine_issues", boom)
    page = todos.render_page("tok")
    assert 'id="td-todo"' in page and "남은 일" in page
    mine = page[page.index('id="td-mine"'):]
    assert 'class="alert"' in mine and "다른 묶음은 이 실패와 무관하다" in mine
    assert "내 차례 조회 실패" in mine


def test_todo_section_failure_isolated(conn, monkeypatch):
    _mk(conn, "내가 함", owner="me", tags="기술지원")

    def boom(*a, **k):
        raise RuntimeError("할 일 조회 실패")
    monkeypatch.setattr(tracker, "open_todos", boom)
    page = todos.render_page("tok")
    todo = page[page.index('id="td-todo"'):page.index("part=rep")]
    assert 'class="alert"' in todo and "다른 묶음은 이 실패와 무관하다" in todo
    assert 'data-kind="mine"' in page[page.index('id="td-mine"'):]


def test_todo_text_links_and_escapes(conn):
    iid = _mk(conn, "<i>제목</i>")
    tracker.add_todos(conn, iid, 1, [("<b>라벨</b>", f"<script>x</script> https://e.x/p 보기 #{iid} #9999 참고")])
    page = todos.render_page("tok")
    assert f'<a href="/issues/{iid}?back=/todos">#{iid}</a> #9999 참고' in page      # 있는 이슈만 링크
    assert "<script>x</script>" not in page and "&lt;script&gt;x&lt;/script&gt;" in page
    assert "<b>&lt;b&gt;라벨&lt;/b&gt;</b>" in page
    assert '<a href="https://e.x/p" target="_blank" rel="noopener">' in page
    assert "<i>제목</i>" not in page


# ── 처리 자리(이슈 #2154) ─────────────────────────────────────────────────────

def test_todo_text_with_place_link_has_no_badge():
    """글 끝 처리 자리 주소는 짧은 이름의 링크 표지로 글 앞에 선다 — 긴 주소가 두 줄 자름에 밀려 폰에서 안 보이던 것."""
    out = todos.todo_text_html("초안 보내기 → https://mail.google.com/mail/u/0/#search/in%3Adrafts")
    assert out.startswith('<a class="td-go" href="https://mail.google.com/mail/u/0/#search/in%3Adrafts" target="_blank"')
    assert "Gmail</a> 초안 보내기" in out and "td-np" not in out and out.count("<a ") == 1
    edit = ("키 → https://cs:8443/?folder=%2Fk&payload=%5B%5B%22openFile%22%2C+%22vscode-remote%3A%2F%2Fcs%2Fk%2Fa%22%5D%5D")
    out = todos.todo_text_html(edit)
    assert "편집기</a> 키" in out and "&amp;payload=" in out
    assert "h.example:9</a>" in todos.todo_text_html("보기 → https://h.example:9/x")
    out = todos.todo_text_html("결정 답 → /issues/1")
    assert "td-go" not in out and "td-np" not in out and 'href="/issues/1' in out
    out = todos.todo_text_html("#12 결정에 답", known_ids={12})
    assert "td-np" not in out and "/issues/12" in out


def test_todo_text_without_link_has_no_place_reason():
    """옛 행처럼 처리 자리가 없는 글 — 글에는 표지를 붙이지 않고(이슈 #2308 판단 7) 까닭을 둘째 값으로 낸다(꼬리 낱말의 title)."""
    out, why = todos.todo_text_parts("사람 몫(Gmail 임시보관함 UID 270)")
    assert out == "사람 몫(Gmail 임시보관함 UID 270)" and why == todos.NO_PLACE_TIP
    assert todos.todo_text_parts("#99 없는 이슈", known_ids=())[1] == todos.NO_PLACE_TIP
    assert todos.todo_text_parts("#12 결정에 답", known_ids={12})[1] is None
    assert todos.todo_text_parts("초안 보내기 → https://mail.google.com/x")[1] is None


def test_todo_text_no_place_reason_goes_to_tail_title():
    out, why = todos.todo_text_parts("담당자에게 넘긴다 · 주소 없음(전화로만 된다 (내선))")
    assert out == "담당자에게 넘긴다" and why == "처리 자리 주소 없음 — 전화로만 된다 (내선)"
    out, why = todos.todo_text_parts("<b>x</b> · 주소 없음(<i>y</i>)")
    assert "<b>" not in out and why == "처리 자리 주소 없음 — <i>y</i>"     # title 자리에서 이스케이프한다(hub_row)
    row = todos.hub_row(kind="todo", key="todo-1", lead="", text_html=out, iid=None, wait="", wait_title="",
                        main_html="", no_place=why)
    assert 'class="td-npw" title="처리 자리 주소 없음 — &lt;i&gt;y&lt;/i&gt;">주소 없음</span>' in row
    assert "<i>" not in row


def test_no_place_section_line_and_tail_word(conn):
    """판단 7 — 행마다 호박색 알약 대신 꼬리 끝 낱말 「주소 없음」(--muted) + 묶음 머리 아래 한 줄 「주소 없는 줄 N — …」(title)."""
    iid = _mk(conn, "이슈")
    tracker.add_todos(conn, iid, 1, [("", "주소 없는 일"), ("", "주소 있는 일 → https://mail.google.com/x"),
                                     ("", "까닭 단 일 · 주소 없음(전화)")])
    page = todos.render_page("tok")
    sec = page[page.index('id="td-todo"'):page.index("part=rep")]
    head = sec[:sec.index('class="td-rows"')]
    assert f'<p class="td-npl" title="{todos.NO_PLACE_HEAD_TIP}">주소 없는 줄 2 — 리포트가 처리 자리 링크를 안 적었다</p>' in head
    t1, t2, t3 = _todo_ids(conn)
    for tid, want in ((t1, True), (t2, False), (t3, True)):
        row = _row_html(page, f"todo-{tid}")
        tail = row[row.index('class="rp-tail"'):row.index('</div>', row.index('class="rp-tail"'))]
        assert (">주소 없음</span>" in tail) is want, tid
        assert tail.rstrip().endswith("주소 없음</span>") is want                    # 꼬리 끝 낱말
    assert "td-np\"" not in page and "처리 자리 주소 없음</span>" not in page          # 옛 알약은 없다
    conn.execute("DELETE FROM human_todo")
    conn.commit()
    assert 'class="td-npl"' not in todos.render_page("tok")


def test_todo_text_place_link_escapes_href_and_title():
    """처리 자리 링크 표지의 href·title 을 따로 잰다 — 한쪽만 뚫려도 다른 쪽 글자로 초록이 되지 않게(리뷰 지적)."""
    out = todos.todo_text_html('보기 → https://x"onmouseover="alert(1)')
    assert 'href="https://x&quot;onmouseover=&quot;alert(1)"' in out
    assert 'title="https://x&quot;onmouseover=&quot;alert(1)"' in out
    assert '"onmouseover="' not in out


# ── 처리 자리 꼬리 — 알림 카드·끝낸 할 일(이슈 #2179) ──────────────────────────

_GMAIL = "https://mail.google.com/mail/u/0/#search/in%3Adrafts%20subject%3A%22%5Bx%5D%22"
_EDIT = "https://cs:8443/?folder=%2Fk&payload=%5B%5B%22openFile%22%2C+%22vscode-remote%3A%2F%2Fcs%2Fk%2Fa%22%5D%5D"


def test_split_place_only_tail_url():
    assert todos.split_place(f"보낸다 → {_GMAIL}") == ("보낸다", _GMAIL)
    assert todos.split_place("가운데 → https://e.x/a 뒤에 글") == ("가운데 → https://e.x/a 뒤에 글", None)
    assert todos.split_place("결정 답 → /issues/1") == ("결정 답 → /issues/1", None)
    assert todos.split_place(None) == ("", None)


def test_card_lines_place_tail_becomes_short_name(conn):
    """알림 카드 「할 일:」 줄 — 글 끝 긴 주소 대신 짧은 이름. 첫 할 일·외 N건·120자 자름은 그대로."""
    iid = _mk(conn, "이슈")
    issue_report.save(conn, iid, "r", _report([["메일 발송", f"초안을 보낸다 → {_GMAIL}"], ["키", f"키 → {_EDIT}"]]))
    card = todos.card_lines(conn, iid)
    assert card.splitlines()[-1] == "할 일: 메일 발송: 초안을 보낸다 → Gmail 외 1건"
    assert "https://" not in card
    issue_report.save(conn, iid, "r2", _report([["", f"키 → {_EDIT}"]]))
    assert todos.card_lines(conn, iid).splitlines()[-1] == "할 일: 키 → 편집기"
    long = "가" * 130
    issue_report.save(conn, iid, "r3", _report([["", f"{long} → {_GMAIL}"]]))
    last = todos.card_lines(conn, iid).splitlines()[-1]
    assert len(last) == len("할 일: ") + todos.LINE_CHARS and last.endswith("…") and "https" not in last
    issue_report.save(conn, iid, "r4", _report([["", "전화한다 · 주소 없음(전화로만)"]]))
    assert todos.card_lines(conn, iid).splitlines()[-1] == "할 일: 전화한다 · 주소 없음(전화로만)"


def test_done_section_place_tail_becomes_link_badge(conn):
    """끝낸 할 일 행 — /todos 행처럼 짧은 이름 링크 표지가 글 앞에 서고 글 끝 주소는 글자로 안 보인다(옛 행도 같다)."""
    iid = _mk(conn, "이슈")
    tracker.add_todos(conn, iid, 1, [("메일 발송", f"초안을 보낸다 → {_GMAIL}"), ("", "전화한다 · 주소 없음(전화로만)")])
    for tid in _todo_ids(conn):
        tracker.todo_done(conn, tid)
    page = todos.render_page("tok")
    done = page[page.index('id="td-done"'):]
    done = done[:done.index("</details>")]
    row = done[done.index("초안을 보낸다") - 600:done.index("초안을 보낸다") + 40]
    assert '<a class="td-go" href="https://mail.google.com/mail/u/0/#search/in%3Adrafts%20subject%3A%22%5Bx%5D%22"' in row
    assert "Gmail</a> 메일 발송: 초안을 보낸다</span>" in row
    assert done.count(_GMAIL) == 2                    # href·title 뿐 — 보이는 글에는 없다
    assert "전화한다 · 주소 없음(전화로만)</span>" in done   # 주소 없음 꼬리는 그대로(이번 판 밖)
    assert "td-np" not in done


def test_no_place_head_count_uses_the_row_predicate(conn):
    """리뷰 I4 — 머리 「주소 없는 줄 N」과 꼬리 낱말 「주소 없음」은 같은 술어(같은 `known_ids`)다. 있는 이슈 `#N` 링크만 든 줄은
    행에서 링크가 서서 꼬리 낱말이 없으니 머리 수에도 들지 않는다."""
    iid = _mk(conn, "이슈")
    tracker.add_todos(conn, iid, 1, [("", f"#{iid} 결정에 답"), ("", "그냥 글"), ("", "#99999 없는 이슈")])
    page = todos.render_page("tok")
    sec = page[page.index('id="td-todo"'):page.index("part=rep")]
    words = sec.count('class="td-npw"')
    m = re.search(r'주소 없는 줄 (\d+) — ', sec)
    assert words == 2 and m and int(m.group(1)) == words


def test_own_section_before_report_todos(conn):
    """이슈 #20787 — 직접 맡은 일과 메모에서 고른 일은 리포트 할 일 앞 「내가 할 일」에 줄로 선다. 기술지원·사람이 띄울 판은 내 차례 이슈 그대로다."""
    a = _mk(conn, "직접 맡은 일", owner="me")
    page = todos.render_page("tok")
    assert 'id="td-h-own">내가 할 일</h2><span class="td-n num">1</span>' in page and 'id="td-mine"' not in page
    assert page.index('id="td-own"') < page.index('id="td-todo"') and '<a href="/issues?t=mine">' in page
    row = _row_html(page, f"own-{a}")
    assert "data-close" in row and 'data-swipe-l="close"' in row
    picked = _mk(conn, "메모에서 담은 일", tags="메모,repo:edge")
    b = _mk(conn, "가나은행 현장", owner="me", tags="기술지원")
    nolaunch = _mk(conn, "사람이 띄울", tags=tracker.NO_LAUNCH_TAG, owner="claude")
    page = todos.render_page("tok")
    assert "메모에서 고른 일" in _row_html(page, f"own-{picked}")
    keys = [re.search(r'data-key="([^"]+)"', r).group(1) for r in _rows(page) if 'data-kind="mine"' in r]
    assert keys == [f"mine-{nolaunch}", f"mine-{b}"]
    assert 'aria-label="내가 할 일 2건 — 그 묶음으로"' in page and 'aria-label="내 차례 이슈 2건 — 그 묶음으로"' in page


def test_no_own_or_mine_section_without_rows(conn):
    page = todos.render_page("tok")
    assert 'id="td-mine"' not in page and 'id="td-own"' not in page


def _fold(page, kind="todo"):
    at = page.index(f'<details class="td-done td-old" id="td-{kind}-old"')
    return page[at:page.index("</details>", at)]


def test_closed_and_old_todos_fold_with_count(conn):
    """이슈 #20787 — 닫힌 이슈의 것과 두 주 지난 것은 묶음 끝에 접힌다. 지우지 않고, 수를 말하고, 필터가 찾을 표식을 그대로 단다."""
    live, shut = _mk(conn, "도는 이슈"), _mk(conn, "닫힌 이슈")
    tracker.add_todos(conn, live, 1, [("", "앞에 설 것"), ("", "오래된 것")])
    tracker.add_todos(conn, shut, 2, [("", "닫힌 것 하나"), ("", "닫힌 것 둘")])
    front, old, s1, s2 = _todo_ids(conn)
    _set_created(conn, old, "2026-01-01T09:00:00")
    tracker.update(conn, shut, state="done")
    page = todos.render_page("tok")
    box = _fold(page)
    assert "접은 할 일" in box and '<span class="td-n num">3</span> — 닫힌 이슈 2 · 14일 지남 1' in box
    assert " open" not in box[:box.index(">")] and "data-wd-fgroup" in box[:box.index(">")]
    assert [t for t in (front, old, s1, s2) if f'data-key="todo-{t}"' in box] == [old, s1, s2]
    assert f'data-key="todo-{front}"' in page and 'data-title="닫힌 것 하나' in box
    assert "이 이슈 할 일" in box                                            # 접힌 묶음 안에서도 모두 했다가 된다
    assert 'id="td-h-todo">리포트 할 일</h2><span class="td-n num">1</span>' in page
    assert '리포트 할 일 1건 — 그 묶음으로' in page and '접은 할 일 <span class="num">3</span></a>' in page
    # 다시 연 이슈의 할 일은 앞으로 돌아온다
    tracker.update(conn, shut, state="open")
    assert '<span class="td-n num">1</span> — 14일 지남 1' in _fold(todos.render_page("tok"))


def test_closed_issue_report_folds_in_fragment(conn, monkeypatch):
    """닫힌 이슈의 안 본 리포트도 접히고, 띠가 읽는 수(`data-counts`)는 앞에 선 것만이다."""
    live, shut = _mk(conn, "도는 이슈"), _mk(conn, "닫힌 이슈")
    for iid in (live, shut):
        tracker.add_report(conn, iid, "리포트", 10)
    tracker.update(conn, shut, state="done")
    monkeypatch.setattr(todos, "_FRAG", {})
    rep = todos.render_fragment("tok", part="rep")
    box = _fold(rep, "rep")
    assert f'data-key="rep-{shut}"' in box and f'data-key="rep-{live}"' not in box and f'data-key="rep-{live}"' in rep
    assert '"rep": 1' in todos.render_fragment("tok", part="top")
    # 닫혀도 안 접게 두면 둘 다 앞에 선다
    defaults.put(conn, "todos.fold_closed", "off")
    monkeypatch.setattr(todos, "_FRAG", {})
    assert "td-rep-old" not in todos.render_fragment("tok", part="rep")


def test_todos_has_row_find_bar_and_row_attrs(conn):
    """필터 칸(#20485 6-1, 판단 56) — 갈래 띠 줄 끝 칸, `.td` 뿌리, 행 속성, 폰 ＋ 칸, 거른 글이 칸에 남는다."""
    iid = _mk(conn, "할 일 이슈 <b>")
    tracker.add_todos(conn, iid, 1, [("메일 발송", "회신 초안을 보낸다 https://x.test/a")])
    _mk(conn, "내가 함", owner="me")
    _mk(conn, "가나은행 현장", owner="me", tags="기술지원")
    page = todos.render_page("tok", q="메일")
    assert '<div class="td" data-wd-rows>' in page
    band = page[page.index('class="td-band"'):page.index('<div class="td-empty"')]
    assert 'placeholder="사유·이슈 번호·제목 필터"' in band and 'data-unit="할 일"' in band and 'value="메일"' in band
    assert 'data-fk="find"' in page
    row = _row_html(page, f"todo-{tracker.open_todos(conn)[0]['id']}")
    m = re.search(r'data-title="([^"]*)" data-ids="(\d+)" data-at="(todo-\d+)"', row)
    assert m and m.group(2) == str(iid) and m.group(3).startswith("todo-")
    assert m.group(1).startswith("메일 발송 회신 초안을 보낸다") and m.group(1).endswith(f"#{iid}") and "<" not in m.group(1)
    assert page.count('data-wd-fgroup') >= 2 and "data-wd-fzero" in page
    assert page.index(ui.ROWFIND_JS[:40]) < page.index(ui.TODOS_JS[:40])
