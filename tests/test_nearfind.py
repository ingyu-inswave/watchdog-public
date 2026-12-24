"""이슈 목록 필터 칸의 제목 층(이슈 #20645) — 느슨한 맞춤 규칙(조사·띄어쓰기·붙여 쓴 낱말 가르기), 급의 차례, 본문 층과 안 겹침, 일부 낱말
층이 서는 때, 두 보기의 그림. 이름은 모두 지어낸 것이다."""
import re

import pytest

import flow_view as fv
import nearfind
import tracker
import widefind
from helpers import index_docs, new_issue
from test_flow_page import _issue, _rows


@pytest.fixture
def conn(tmp_path, monkeypatch):
    c = tracker.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _find(conn, q, **kw):
    return nearfind.find(conn, q, widefind.load_said(conn, q), **kw)


def _got(near):
    return [(r.iid, r.grade) for r in near.rows]


@pytest.mark.parametrize("w,want", [("메뉴를", "메뉴"), ("이슈에서는", "이슈"), ("설치로", "설치"), ("회의", "회의"), ("차이", "차이"),
                                    ("Menu를", "menu"), ("menu", "menu"), ("", "")])
def test_stem_takes_one_longest_josa_and_keeps_two_letters(w, want):
    assert nearfind.stem(w) == want


@pytest.mark.parametrize("q,title,ok", [
    ("푸시알림", "푸시 알림 다시 짜기", True), ("푸시알림을", "푸시-알림 다시", True), ("메뉴를 묶음", "메뉴 묶음 고치기", True),
    ("메뉴 묶음", "메뉴 고치기", False), ("가나", "보가 나온다", False),           # 두 글자는 낱말 경계에 안 걸친다
    ("시알림", "푸시 알림", False),                                               # 낱말 가운데서 시작하면 안 맞는다
    ("메뉴를 7", "메뉴 묶음", True), ("메뉴를 8", "메뉴 묶음", False)])            # 번호꼴 낱말은 번호 앞자리 그대로
def test_loose_match_rules(q, title, ok):
    assert nearfind.loose_match(q, title, 71) is ok


def test_split_word_uses_only_words_seen_in_titles():
    ts = [nearfind._title(t) for t in ("이슈 목록", "통합 검색 창", "창 크기", "창 자리", "board key")]
    assert nearfind.split_word("이슈검색", ts) == ["이슈", "검색"]
    assert nearfind.split_word("검색창", ts) == ["검색", "창"]                      # 홀로 세 번 넘게 선 한 글자
    assert nearfind.split_word("이슈큐", ts) == ["이슈큐"] and nearfind.split_word("keyboard", ts) == ["keyboard"]
    assert nearfind.relax("이슈검색을 12", ts) == "이슈 검색 12" and nearfind.relax("이슈 검색", ts) == "이슈 검색"


def test_find_orders_exact_first_then_loose_new_first(conn):
    old = new_issue(conn, "감사로그 쪽 넘김")
    a, b = new_issue(conn, "감사 로그가 느리다"), new_issue(conn, "감사 로그 시험")
    new_issue(conn, "로그 감사")                                                  # 떨어진 낱말은 앞 급이 있으면 안 선다
    assert _got(_find(conn, "감사로그")) == [(old, 0), (b, 2), (a, 2)]
    assert _got(_find(conn, "감사로그", ids={a})) == [(a, 2)]


def test_split_grade_only_when_nothing_else_matches(conn):
    a = new_issue(conn, "검색 창에서 이슈 열기")
    n = _find(conn, "이슈검색")
    assert _got(n) == [(a, 3)] and n.words == "이슈 검색"
    assert _find(conn, "12 #3") == nearfind.EMPTY and _find(conn, "") == nearfind.EMPTY


def test_exact_title_is_not_split_for_the_body_layer(conn):
    """규칙 그대로 맞은 말은 가르지 않는다(리뷰) — 「대화」와 「창」이 따로 든 이슈가 「대화창」의 본문 층을 채우지 않고, 홀로 선 「창」도 안 칠한다."""
    a = new_issue(conn, "대화창 여는 자리")
    for k in range(4):
        new_issue(conn, f"대화 {k}: 새 창 으로")
    n = _find(conn, "대화창")
    assert _got(n) == [(a, 0)] and n.words == ""
    assert _find(conn, "대화창을").words == "대화 창"                              # 느슨하게만 맞으면 가른다
    b = new_issue(conn, "대화창을 닫는다")
    n = _find(conn, "대화창을")
    assert _got(n) == [(b, 0), (a, 2)] and n.words == "대화창"                     # 규칙 그대로 맞은 것이 있으면 조사만 뗀다


def test_sealed_old_number_stays_out_of_the_body_layer(conn, monkeypatch):
    """팀으로 올려 봉한 옛 번호(리뷰) — 제목 층의 모집단에 없어 `hide` 에도 없지만, 제목이 맞으면 본문 층에도 안 선다."""
    old, new = new_issue(conn, "코뿔소 우리 청소"), new_issue(conn, "코뿔소 우리 청소")
    other = new_issue(conn, "본문 이슈")
    index_docs([dict(kind="issue", key=f"i:{i}", title=t, body="코뿔소 본문", label=str(i), href=f"/issues/{i}")
                for i, t in ((old, "코뿔소 우리 청소"), (new, "코뿔소 우리 청소"), (other, "본문 이슈"))])
    monkeypatch.setattr(tracker, "_promoted_sql", lambda c: f" AND issue_task.id NOT IN ({old})")
    near, body = nearfind.look(conn, "코뿔소", widefind.EMPTY_SAID)
    assert _got(near) == [(new, 0)] and [r.iid for r in body.rows] == [other]


def test_look_shows_part_only_without_a_title_match(conn):
    a = new_issue(conn, "답에 다른 파일도 붙인다")
    b = new_issue(conn, "파일 첨부 칩 크기")
    near, _body = nearfind.look(conn, "답변에 파일 첨부", widefind.EMPTY_SAID)
    assert near.rows == () and [(p.iid, p.words) for p in near.part] == [(b, ("파일", "첨부")), (a, ("파일",))]
    near, _body = nearfind.look(conn, "파일 첨부", widefind.EMPTY_SAID)
    assert _got(near) == [(b, 0)] and near.part == ()


def test_part_puts_the_rare_word_before_the_common_one(conn):
    """맞은 낱말 수가 같으면 드문 낱말을 맞힌 쪽이 앞이다 — 번호가 더 새것인 흔한 맞음이 위를 채우지 않는다."""
    rare = new_issue(conn, "임시 자리 청소")
    common = [new_issue(conn, f"임시 폴더 {k}") for k in range(3)]
    near, _body = nearfind.look(conn, "임시 폴더 청소 주기", widefind.EMPTY_SAID)
    assert [p.iid for p in near.part] == [rare, *reversed(common)]


NEAR = nearfind.Near((nearfind.NearRow(1, "필터 칸", "진행", 0, None), nearfind.NearRow(9, "필터 <b>끝", "완료", 0, None),
                      nearfind.NearRow(8, "필 터", "완료", 2, None)), "필 터",
                     (nearfind.PartRow(7, "일부", "열림", ("칸", "필터")),))


def test_turn_layer_skips_shown_rows_and_sits_before_body():
    body = widefind.Body((widefind.BodyRow(6, "본문", "열림", "issue", "…", "/issues/6"),), False, "ok")
    h = fv.render_list(_rows([_issue(1, title="필터 칸")]), token="T", q="필터", near=NEAR, body=body)
    assert re.findall(r'data-key="(xname|xbody|xpart)-(\d+)"', h) == [("xname", "9"), ("xname", "8"), ("xbody", "6"), ("xpart", "7")]
    assert 'data-xname="2"' in h and "제목이 맞는 다른 이슈 2건" in h and "필터 &lt;b&gt;끝" in h and 'data-qw="필 터"' in h
    assert "data-xname" not in fv.render_list(_rows([_issue(1, title="필터 칸")]), token="T", q="", near=NEAR)


def test_near_section_cap_and_made_view_takes_only_loose_rows():
    many = nearfind.Near(tuple(nearfind.NearRow(i, "가", "완료", 0, None) for i in range(1, 26)), "", ())
    h = fv.near_section(many, "가")
    assert h.count('class="wf-xb"') == fv.NEAR_CAP and "5건 더 — 만든 순에서 모두 보기" in h and 'data-xname="25"' in h
    assert fv.near_section(many, "가", made=True) == ""
    assert re.findall(r'data-key="xname-(\d+)"', fv.near_section(NEAR, "필터", made=True)) == ["8"]
