"""결정 화면이 보는 저장소를 따른다(이슈 #20179 판 4 작업 6 — 판단 60·73·86, 갈림길 2).

거르는 값은 `ui.shown_scope()`(잠시 보기가 이긴다)다. 결정 행은 이슈의 범위, 질문 카드는 카드 이슈의 범위, 권한 요청은 `permask.waiting` 이 단
`scope`(이슈 없는 요청은 작업 폴더의 저장소)로 거른다. 「전체」면 줄 둘째 줄 맨 앞에 저장소 이름이 선다.
"""
import re

import pytest

import decisions
import repos
import scope
import tracker
import ui


@pytest.fixture(autouse=True)
def clean_scope():
    ui.clear_scope()
    yield
    ui.clear_scope()


@pytest.fixture
def db(monkeypatch):
    """이슈 셋 — EdgeSquare(edge), claude-home(claude), 「안 정함」. 결정은 이슈마다 하나. 질문 카드·권한 요청은 없다(시험마다 심는다)."""
    monkeypatch.setattr(decisions, "question_cards", lambda conn: [])
    monkeypatch.setattr(decisions, "waiting_perms", lambda conn: [])
    conn = tracker.connect()
    a = tracker.create(conn, "엣지 일", size="S", tags="repo:edge")
    b = tracker.create(conn, "홈 일", size="S", tags="repo:claude")
    c = tracker.create(conn, "안 정한 일", size="S")
    dids = {k: tracker.add_decision(conn, iid, title=f"{k} 물음", body="b", options=["가", "나"])
            for k, iid in (("a", a), ("b", b), ("c", c))}
    conn.commit()
    yield conn, {"a": a, "b": b, "c": c}, dids
    conn.close()


def _dec_keys(html):
    return {int(n) for n in re.findall(r'data-key="dec-(\d+)"', html)}


def _names(html):
    return re.findall(r'<span class="dl-rp( un)?">([^<]*)</span>', html)


def test_open_view_rows_follow_shown_scope(db):
    _conn, i, _d = db
    assert _dec_keys(decisions.render_page("tok", {})) == {i["a"], i["b"], i["c"]}
    ui.set_scope("edge", None)
    assert _dec_keys(decisions.render_page("tok", {})) == {i["a"]}
    ui.set_scope("edge", "claude")                       # 잠시 보기가 이긴다
    assert _dec_keys(decisions.render_page("tok", {})) == {i["b"]}
    ui.set_scope("", None)                               # 「안 정함」
    assert _dec_keys(decisions.render_page("tok", {})) == {i["c"]}
    ui.set_scope("edge", scope.PEEK_ALL)                 # 잠시 전체
    assert _dec_keys(decisions.render_page("tok", {})) == {i["a"], i["b"], i["c"]}


def test_badge_head_counts_only_the_scope(db):
    ui.set_scope("claude", None)
    html = decisions.render_page("tok", {})
    assert '<span class="card-title">답할 결정</span><span class="pill idle num">1</span>' in html


def test_all_scope_puts_the_repo_name_first_on_the_second_line(db):
    """판단 60 — 「전체」면 꼬리 줄 맨 앞 「관제소 · 결정 · #n · …」, 「안 정함」은 경고색(`un`). 범위를 고르면 이름이 없다."""
    _conn, i, _d = db
    html = decisions.render_page("tok", {})
    assert sorted(_names(html)) == sorted([("", "EdgeSquare"), ("", "claude-home"), (" un", repos.UNDECIDED_NAME)])
    row = html.split(f'data-key="dec-{i["a"]}"', 1)[1].split("</a>", 1)[0]
    assert re.search(r'<span class="dl-sub"><span class="dl-rp">EdgeSquare</span> · <span class="dl-k">결정</span>', row)
    ui.set_scope("edge", None)
    assert _names(decisions.render_page("tok", {})) == []


def test_parked_rows_follow_scope_and_carry_names(db):
    conn, i, d = db
    tracker.defer_decision(conn, d["b"], True)
    conn.commit()
    html = decisions.render_page("tok", {})
    assert f'data-key="park-{i["b"]}"' in html
    park = html.split(f'data-key="park-{i["b"]}"', 1)[1].split("</a>", 1)[0]
    assert '<span class="dl-rp">claude-home</span> · ' in park
    ui.set_scope("edge", None)
    assert f'data-key="park-{i["b"]}"' not in decisions.render_page("tok", {})


def test_record_views_follow_scope(db):
    conn, i, d = db
    conn.execute("UPDATE issue_decision SET state='expired' WHERE id IN (?,?)", (d["a"], d["b"]))
    conn.commit()
    ui.set_scope("claude", None)
    for f in ("all", "expired"):
        html = decisions.render_page("tok", {"f": [f]})
        assert set(map(int, re.findall(r'class="card dz" data-iid="(\d+)"', html))) == {i["b"]}, f
    ui.set_scope("edge", None)
    html = decisions.render_page("tok", {"f": ["expired"]})
    assert set(map(int, re.findall(r'class="card dz" data-iid="(\d+)"', html))) == {i["a"]}


def _revert_ids(html):
    return {int(n) for n in re.findall(r'<li class="ev-row[^>]* data-ids="(\d+)"', html)}


def test_reverts_follow_scope(db):
    """사람이 안 고른 답도 이슈 범위로 거른다 — 「세션이 정한 것」 보기의 행과 열림 보기의 건수 줄."""
    conn, i, d = db
    for k in ("a", "b"):
        tracker.answer_decision(conn, d[k], answer="가", answer_opt=1, by="default-auto")
    conn.commit()
    assert _revert_ids(decisions.render_page("tok", {"f": ["revert"]})) == {i["a"], i["b"]}
    assert "세션이 정한 것 2건" in decisions.render_page("tok", {})
    ui.set_scope("claude", None)
    assert _revert_ids(decisions.render_page("tok", {"f": ["revert"]})) == {i["b"]}
    assert "세션이 정한 것 1건" in decisions.render_page("tok", {})
    ui.set_scope("", None)
    assert _revert_ids(decisions.render_page("tok", {"f": ["revert"]})) == set()
    assert "?f=revert\">세션이 정한 것 " not in decisions.render_page("tok", {})


def test_question_cards_and_perms_follow_scope(db, monkeypatch):
    """질문 카드는 카드 이슈의 범위, 권한 요청은 `permask.waiting` 의 `scope`(이슈 없는 요청은 폴더) — 「전체」 이름은 이슈가 있으면
    그 저장소, 이슈 없는 요청은 「<저장소> 폴더」, 폴더를 못 읽었으면 「폴더 모름」."""
    _conn, i, _d = db
    cards = [{"iid": i["a"], "question": "엣지 물음", "late": False, "path": f'/issues/{i["a"]}/talk', "title": "t"},
             {"iid": i["b"], "question": "홈 물음", "late": False, "path": f'/issues/{i["b"]}/talk', "title": "t"}]
    perms = [{"id": 1, "iid": None, "scope": "edge", "who": "세션", "line": "Bash: ls", "created": "", "path": "/p/1",
              "title": ""},
             {"id": 2, "iid": i["b"], "scope": "claude", "who": f'#{i["b"]} 세션', "line": "Bash: pwd", "created": "",
              "path": "/p/2", "title": "홈 일"},
             {"id": 3, "iid": None, "scope": repos.NO_ISSUE, "who": "세션", "line": "Bash: id", "created": "",
              "path": "/p/3", "title": ""}]
    monkeypatch.setattr(decisions, "question_cards", lambda conn: [dict(c) for c in cards])
    monkeypatch.setattr(decisions, "waiting_perms", lambda conn: [dict(p) for p in perms])
    html = decisions.render_page("tok", {})
    for k in ("perm-1", "perm-2", "perm-3", f'qc-{i["a"]}', f'qc-{i["b"]}'):
        assert f'data-key="{k}"' in html
    names = dict(re.findall(r'data-key="(perm-\d+|qc-\d+)".*?<span class="dl-rp(?: un)?">([^<]*)</span>', html))
    assert names == {"perm-1": "EdgeSquare 폴더", "perm-2": "claude-home", "perm-3": "폴더 모름",
                     f'qc-{i["a"]}': "EdgeSquare", f'qc-{i["b"]}': "claude-home"}
    ui.set_scope("edge", None)
    html = decisions.render_page("tok", {})
    assert 'data-key="perm-1"' in html and f'data-key="qc-{i["a"]}"' in html
    assert 'data-key="perm-2"' not in html and 'data-key="perm-3"' not in html and f'data-key="qc-{i["b"]}"' not in html
    assert "권한 요청 1건" in html and "질문 카드 1건" in html
    assert _names(html) == []


def test_perms_only_do_not_raise_an_empty_card(db, monkeypatch):
    """판단 86 — 위에 권한 요청이 있고 답할 결정이 0건이면 빈 카드(「대기 중인 결정 없음」·「답할 결정 0건」)를 세우지 않는다. 밀어 둔
    결정이 있으면 그 한 줄(접힌 줄)만."""
    conn, i, d = db
    perms = [{"id": 9, "iid": None, "scope": "edge", "who": "세션", "line": "Bash: ls", "created": "", "path": "/p/9",
              "title": ""}]
    monkeypatch.setattr(decisions, "waiting_perms", lambda conn: [dict(p) for p in perms])
    conn.execute("UPDATE issue_decision SET state='answered' WHERE id IN (?,?,?)", (d["a"], d["b"], d["c"]))
    conn.commit()
    html = decisions.render_page("tok", {})
    assert 'data-key="perm-9"' in html
    assert "대기 중인 결정 없음" not in html and "답할 결정 0건" not in html and 'class="card dlist"' not in html
    a2 = tracker.add_decision(conn, i["a"], title="밀어 둔 물음", body="b", options=["가", "나"])
    tracker.defer_decision(conn, a2, True)
    conn.commit()
    html = decisions.render_page("tok", {})
    card = html.split('<div class="card dlist" data-wd-fgroup>', 1)[1]
    assert card.startswith('<details class="dfr" data-wd-fgroup') and "밀어 둔 결정 1건 — 배지·재알림에서 빠짐" in card
    assert "밀어 둔 것</span>" not in html                    # 「답할 결정 N건 — … 밀어 둔 것」 머리 카드가 아니다


def test_scoped_empty_state_names_the_scope_and_counts_the_others(db):
    """r2 12절 — 고른 저장소에 답할 결정 0건이면 「<이름>에 답할 결정 0건」, 다른 저장소에 남은 것이 있으면 그 수와 「저장소 고르기」."""
    conn, i, d = db
    conn.execute("UPDATE issue_decision SET state='answered' WHERE id=?", (d["b"],))
    conn.commit()
    ui.set_scope("claude", None)
    html = decisions.render_page("tok", {})
    assert "claude-home에 답할 결정 0건" in html
    assert "다른 저장소에 손댈 것이 2건 있다." in html
    assert re.search(r'<a class="ni-new" href="/decisions\?repo=all" data-scope-open data-keep-label="next">.*?저장소 고르기</a>', html)
    assert "대기 중인 결정 없음" not in html
    conn.execute("UPDATE issue_decision SET state='answered'")
    conn.commit()
    html = decisions.render_page("tok", {})
    empty = html[html.index('<div class="sc-empty">'):]
    empty = empty[:empty.index("</div></div>")]          # 빈 상태 카드만 — 레일 머리의 보는 저장소 고르개(작업 7)에도 그 낱말이 있다
    assert "claude-home에 답할 결정 0건" in empty and "다른 저장소" not in empty and "저장소 고르기" not in empty
    ui.clear_scope()
    assert "대기 중인 결정 없음" in decisions.render_page("tok", {})       # 「전체」는 지금 글 그대로


# ── 판단 73 · 갈림길 2 — 범위 밖의 닫힌 결정 알림 ──────────────────────────────────

@pytest.fixture
def closed(db):
    conn, i, d = db
    repos.add(conn, "claude", github="own/claude", base="main")
    repos.add(conn, "edge", github="own/edge", base="main")
    conn.execute("UPDATE issue_decision SET state='answered' WHERE id IN (?,?,?)", (d["a"], d["b"], d["c"]))
    conn.commit()
    return conn, i, d


def test_closed_decision_out_of_scope_redirects_with_a_peek(closed):
    _conn, _i, d = closed
    q = {"d": [str(d["b"])]}
    assert decisions.focus_redirect(q) == f'/decisions?f=all&d={d["b"]}'            # 「전체」는 다 보인다
    ui.set_scope("claude", None)
    assert decisions.focus_redirect(q) == f'/decisions?f=all&d={d["b"]}'            # 범위 안
    ui.set_scope("edge", None)
    assert decisions.focus_redirect(q) == f'/decisions?f=all&d={d["b"]}&repo=claude'
    assert decisions.focus_redirect({"d": [str(d["c"])]}) == f'/decisions?f=all&d={d["c"]}&repo={scope.UNDECIDED}'
    ui.set_scope("edge", "claude")                         # 들어온 주소의 잠시 보기가 아니라 기억한 범위로 잰다
    assert decisions.focus_redirect(q) == f'/decisions?f=all&d={d["b"]}&repo=claude'


def test_closed_decision_on_unregistered_repo_peeks_all(closed):
    """등록 밖 저장소 키는 낱말로 못 실어(잠시 보기가 접힌다) 「전체」로 잠시 본다 — 그래야 초점 행이 선다."""
    conn, _i, _d = closed
    z = tracker.create(conn, "모르는 저장소 일", size="S", tags="repo:zzz-gone")
    dz = tracker.add_decision(conn, z, title="t", body="b", options=["가", "나"])
    conn.execute("UPDATE issue_decision SET state='answered' WHERE id=?", (dz,))
    conn.commit()
    ui.set_scope("edge", None)
    assert decisions.focus_redirect({"d": [str(dz)]}) == f"/decisions?f=all&d={dz}&repo=all"


def test_open_decision_still_goes_to_the_talk_face(db):
    _conn, i, d = db
    ui.set_scope("edge", None)
    assert decisions.focus_redirect({"d": [str(d["b"])]}) == f'/issues/{i["b"]}/talk#dec-{d["b"]}'


def test_peek_from_redirect_shows_the_focus_row(closed):
    _conn, i, d = closed
    ui.set_scope("edge", None)
    loc = decisions.focus_redirect({"d": [str(d["b"])]})
    peek = loc.rsplit("repo=", 1)[1]
    ui.set_scope("edge", scope.parse(peek, _conn)[1])
    html = decisions.render_page("tok", {"f": ["all"], "d": [str(d["b"])]})
    assert f'data-iid="{i["b"]}"' in html and f'data-iid="{i["a"]}"' not in html
