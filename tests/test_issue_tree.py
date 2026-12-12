"""이슈 트리 표현(관제소 이슈 — 메인/후속 구분).

접힌 행: 굵은 제목 = 사슬 시작점(메인), 그 아래 `└ #현재판`.
펼친 보기: 구성원이 깊이만큼 들여써져 사슬이 모여 보인다.
계보 카드: 갈래 있는 사슬도 깊이로 보인다."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import issues  # noqa: E402
import tracker  # noqa: E402
from test_lineage import _mk, _chain3  # noqa: E402


def test_chain_of_carries_depth():
    conn = tracker.connect()
    a, b, c = _chain3(conn)
    d = _mk(conn, "갈래", parent_id=a)          # a 의 두 번째 자식
    chain = tracker.chain_of(conn, c)
    depth = {r["id"]: r["_depth"] for r in chain}
    assert depth == {a: 0, b: 1, c: 2, d: 1}
    conn.close()


def test_collapsed_row_leads_with_root_and_indents_current():
    """root done + 말단 open: 굵은 제목은 root, 현재 판은 그 아래 └ 줄.
    전이 버튼은 여전히 말단(표시 이슈) 것이다."""
    conn = tracker.connect()
    a = _mk(conn, "메인")
    b = _mk(conn, "후속1", parent_id=a)
    tracker.update(conn, a, state="done")
    conn.close()
    html = issues.render_issues_page("TOK")
    assert (f'<div class="row-name"><a href="/issues/{a}" data-wd-name>#{a} 메인</a>'
            in html)
    assert (f'<div class="row-tree">└ <a href="/issues/{b}" data-wd-name>#{b} 후속1</a>'
            in html)
    assert "↳ 부모" not in html                   # 브레드크럼은 트리 줄로 대체
    assert f'action="/issues/{b}/state"' in html


def test_expanded_rows_are_indented_and_clustered():
    """펼침: 사슬 구성원이 깊이 클래스(d1·d2)로 들여써지고, 다른 미완 이슈가
    사슬 사이에 끼지 않는다(경로 순 정렬)."""
    conn = tracker.connect()
    a, b, c = _chain3(conn)
    other = _mk(conn, "딴 이슈")
    conn.close()
    html = issues.render_issues_page("TOK", expand=True)
    def _row_cls(iid, title):
        """그 이슈 제목 바로 앞 행 컨테이너의 class 토큰 집합.

        `row-name`·`row-tree` 가 아닌 **행** 컨테이너만 잡는다. 클래스를
        문자열로 통째 대조하지 않는 이유(이슈 #707): 행에는 깊이 말고도
        `rowform`(판정 칸이 붙는 행) 같은 토큰이 함께 설 수 있어, 리터럴
        대조는 들여쓰기와 무관한 변경에 깨진다."""
        i = html.index(f">#{iid} {title}<")
        j = max(m.start() for m in re.finditer(r'<div class="row[ "]', html[:i]))
        return set(re.match(r'<div class="([^"]*)"', html[j:]).group(1).split())
    assert "d1" in _row_cls(b, "후속1")
    assert "d2" in _row_cls(c, "후속2")
    pa, pb, pc, po = (html.index(f">#{i} ") for i in (a, b, c, other))
    assert pa < pb < pc and (po < pa or po > pc)
    # 직전 행이 부모면 브레드크럼 없음
    assert "↳ 부모" not in html


def test_expanded_child_without_parent_above_gets_crumb():
    """부모가 완료 카드로 빠져 바로 위에 없으면 브레드크럼으로 부모를 알린다."""
    conn = tracker.connect()
    a = _mk(conn, "메인")
    b = _mk(conn, "후속1", parent_id=a)
    tracker.update(conn, a, state="done")
    conn.close()
    html = issues.render_issues_page("TOK", expand=True)
    assert f'↳ 부모 <a href="/issues/{a}">#{a} 메인</a>' in html


def test_lineage_card_indents_by_depth():
    conn = tracker.connect()
    a, b, c = _chain3(conn)
    conn.close()
    _code, html = issues.render_issue_detail("TOK", c)
    # 일 층의 나무(이슈 #20134)는 지금 이슈 줄에 `cur` 를 더한다 — 들여쓰기 갈래 `d1`·`d2` 는 그대로다
    assert re.search(r'class="row d1( cur)?"', html) and re.search(r'class="row d2( cur)?"', html)


def test_expanded_sibling_branch_has_no_noise_crumb():
    """형제 갈래(A→B, A→C): C 의 부모 A 는 두 줄 위에 보이므로 크럼 없음."""
    conn = tracker.connect()
    a = _mk(conn, "메인")
    b = _mk(conn, "갈래1", parent_id=a)
    c = _mk(conn, "갈래2", parent_id=a)
    conn.close()
    html = issues.render_issues_page("TOK", expand=True)
    pa, pb, pc = (html.index(f">#{i} ") for i in (a, b, c))
    assert pa < pb < pc
    assert "↳ 부모" not in html
