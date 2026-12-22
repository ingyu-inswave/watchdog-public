"""이슈 트리 표현(관제소 이슈 — 메인/후속 구분).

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


def test_lineage_card_indents_by_depth():
    conn = tracker.connect()
    a, b, c = _chain3(conn)
    conn.close()
    _code, html = issues.render_issue_detail("TOK", c)
    # 일 층의 나무(이슈 #20134)는 지금 이슈 줄에 `cur` 를 더한다 — 들여쓰기 갈래 `d1`·`d2` 는 그대로다
    assert re.search(r'class="row d1( cur)?"', html) and re.search(r'class="row d2( cur)?"', html)
