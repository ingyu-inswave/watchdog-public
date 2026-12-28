"""이슈 참조 링크 공용 함수(이슈 #715 작업 1·2).

`ui.issue_refs`/`ui.link_refs` 는 **본문에서 이슈 번호를 찾아 앵커로 바꾸는**
순수 함수다. 존재 확인은 안 한다 — 확인은 tracker 를 아는 호출부가 하고
`known_ids` 로 넘긴다. 없는 곳으로 보내는 링크는 없느니만 못하기 때문이다.

여기서 지키는 것 넷.
① `known_ids` 밖 번호는 글자로 남는다.
② 대괄호형 세 갈래와 맨 `#714` 를 모두 잡는다.
③ 이미 앵커 안인 참조는 다시 안 감싼다(두 번 통과해도 같은 결과).
④ HTML 엔티티 `&#39;` 를 이슈 번호로 읽지 않는다 — 이스케이프된 본문엔 흔하다.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import gitlog  # noqa: E402
import pytest  # noqa: E402
import ui  # noqa: E402
from helpers import (calls_in, is_none_literal,  # noqa: E402
                     module_sources)

_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ── issue_refs ────────────────────────────────────────────────────────


def test_issue_refs_collects_all_shapes():
    got = ui.issue_refs("[#704] x [#90,#92] y [#97][Matrix] z #714")
    assert got == {704, 90, 92, 97, 714}


def test_issue_refs_skips_html_entity():
    assert ui.issue_refs("it&#39;s #12") == {12}


def test_issue_refs_empty():
    assert ui.issue_refs("") == set()
    assert ui.issue_refs(None) == set()


# ── link_refs ─────────────────────────────────────────────────────────


def test_bracket_single_and_plural():
    assert ui.link_refs("[#704] 제목") == (
        '[<a href="/issues/704">#704</a>] 제목')
    assert ui.link_refs("[#90,#92] 제목") == (
        '[<a href="/issues/90">#90</a>,<a href="/issues/92">#92</a>] 제목')


def test_two_stage_bracket_keeps_second_group():
    got = ui.link_refs("[#97][Matrix] 제목")
    assert got == '[<a href="/issues/97">#97</a>][Matrix] 제목'


def test_bare_ref_is_linked():
    assert ui.link_refs("후속 #714 참고") == (
        '후속 <a href="/issues/714">#714</a> 참고')


def test_bare_ref_needs_non_alnum_prefix():
    assert ui.link_refs("a#12") == "a#12"
    assert ui.link_refs("2026#12") == "2026#12"


def test_html_entity_is_not_a_ref():
    """이스케이프된 본문의 `&#39;`(작은따옴표)를 이슈 #39 로 읽으면 안 된다."""
    assert ui.link_refs("it&#39;s fine") == "it&#39;s fine"
    assert ui.link_refs(ui.esc("it's #12")) == (
        'it&#x27;s <a href="/issues/12">#12</a>')


def test_known_ids_filters():
    got = ui.link_refs("[#90,#92] 와 #714", known_ids={90, 714})
    assert got == ('[<a href="/issues/90">#90</a>,#92] 와 '
                   '<a href="/issues/714">#714</a>')


def test_known_ids_empty_set_links_nothing():
    """빈 집합은 None 과 다르다 — '하나도 실존하지 않는다' 는 확인 결과다."""
    assert ui.link_refs("[#704] x", known_ids=set()) == "[#704] x"


def test_idempotent_inside_anchor():
    once = ui.link_refs("[#12] 와 #13")
    assert ui.link_refs(once) == once


def test_existing_anchor_is_left_alone():
    src = '<a href="/issues/12">#12</a> 뒤 #13'
    got = ui.link_refs(src)
    assert got == '<a href="/issues/12">#12</a> 뒤 <a href="/issues/13">#13</a>'


def test_anchor_with_attributes_is_left_alone():
    src = '<a class="x" href="/issues/12" target="_blank">보기 #12</a>'
    assert ui.link_refs(src) == src


# ── 이슈 번호일 수 없는 긴 숫자(이슈 #20732) ─────────────────────────────


@pytest.mark.parametrize("digits", [10, 19, 5000])
def test_too_long_number_stays_text(digits):
    """5,000자리는 `int()` 가 ValueError 를 내고, 19자리부터는 SQLite 정수 범위를 넘어 조회가 통째로 진다 —
    글자로 남기고 옆의 보통 번호는 그대로 링크한다. 앞 9자리만 번호로 읽지도 않는다."""
    big = "9" * digits
    src = f"보통 #12 와 #{big} 그리고 [#{big}] [#13,#{big}] 끝"
    assert ui.issue_refs(src) == {12, 13}
    assert ui.link_refs(src) == src.replace("#12", '<a href="/issues/12">#12</a>').replace("#13", '<a href="/issues/13">#13</a>')


def test_nine_digit_number_is_still_a_ref():
    assert ui.issue_refs("#999999999 [#1,123456789]") == {999999999, 1, 123456789}


# ── gitlog 위임 ───────────────────────────────────────────────────────


def test_gitlog_link_issues_delegates_and_checks():
    assert 'href="/issues/12"' in gitlog.link_issues("[#12] x", known_ids={12})
    assert gitlog.link_issues("[#12] x", known_ids={13}) == "[#12] x"


def test_gitlog_link_issues_none_links_all():
    """None 은 '확인 안 함' — 이행·테스트용 갈래다(생산 경로엔 안 남긴다)."""
    assert 'href="/issues/12"' in gitlog.link_issues("[#12] x")


# ── 생산 경로 그물 ────────────────────────────────────────────────────


def _gitlog_link_calls(names):
    """루트 전체에서 **gitlog 의** 링크 함수를 부르는 자리.

    한 파일만 재면 그 파일 밖의 호출부는 그물 밖이다(리뷰 이연 지적) — 커밋
    제목을 그리는 호출부가 늘면 옛 그물은 그것을 못 봤다. 목록·훑기는
    `tests/helpers.py` 한 벌을 쓴다."""
    out = []
    for path in module_sources():
        own = os.path.basename(path) == "gitlog.py"
        out += calls_in(path, names, module="gitlog", bare_ok=own)
    return out


def test_gitlog_call_sites_always_pass_known_ids():
    """`known_ids=None`(확인 없이 전부 링크)을 생산 경로에 남기지 않는다."""
    calls = _gitlog_link_calls({"_head_card", "_commit_rows", "link_issues"})
    assert len(calls) >= 4, f"호출을 못 찾았다 — 그물이 fail-open 이다: {calls}"
    bad = [(f, n, ln) for f, n, ln, _a, kw in calls
           if "known_ids" not in kw or is_none_literal(kw["known_ids"])]
    assert not bad, f"known_ids 를 안 넘기는 호출: {bad}"


def test_git_view_call_sites_pass_the_resolver():
    """`gitlog.render_page` 를 부르는 곳은 **전부** 실존 확인 함수를 넘긴다.

    확인 함수가 빠지면 커밋 제목의 링크가 다시 무검증이 된다. `render_page`
    라는 이름은 화면 모듈마다 있으므로 `gitlog.` 로 부른 것만 센다."""
    calls = _gitlog_link_calls({"render_page"})
    assert calls, "gitlog.render_page 호출을 못 찾았다 — 그물이 fail-open 이다"
    bad = [(f, ln) for f, _n, ln, _a, kw in calls
           if "known_of" not in kw or is_none_literal(kw["known_of"])]
    assert not bad, f"known_of 를 안 넘기는 호출: {bad}"


# ── 겹친 앵커 전 화면 훑기(이슈 #715 작업 3~7) ──────────────────────────
#
# 참조 링크를 심은 화면은 **원래 앵커가 있던 자리**다. `<a>` 안에 `<a>` 를
# 넣으면 브라우저가 바깥 링크를 거기서 끊는데, 화면은 멀쩡해 보이고 링크
# 단언도 초록이라 이 그물 없이는 아무도 모른다. 알림함 한 곳만 재면 나머지
# 일곱 화면은 다음 판에서 조용히 깨진다.

import re  # noqa: E402

import pytest  # noqa: E402
import tracker  # noqa: E402

_NESTED_A_RE = re.compile(r"<a\b[^>]*>(?:(?!</a>).)*<a\b", re.S)
# `<style>`·`<script>` 는 먼저 걷는다 — 이 저장소의 CSS 주석엔 `` `<a>` `` 처럼
# 태그를 글자로 적은 설명이 흔해서, 안 걷으면 그 글자가 겹친 앵커로 잡힌다
# (실측: `/calendar` 가 그랬다).
_CODE_BLOCK_RE = re.compile(r"<style\b.*?</style>|<script\b.*?</script>",
                            re.S | re.I)


def _seed_everything():
    """참조가 실제로 링크되는 자리를 전부 채운 한 벌(달력 일정은 google 플러그인 몫 —
    `plugins/google/tests/test_link_refs_google.py`, 판 G)."""
    import notify
    conn = tracker.connect()
    try:
        a = tracker.create(conn, "기준 이슈", size="M")
        b = tracker.create(conn, f"후속 #{a} 검토", size="M",
                           due=tracker.today_str(),
                           promised=tracker.today_str())
        notify.emit("decision", f"결정 필요: #{a}", body=f"본문 #{a} · #{b}",
                    issue_id=a, now="2026-08-21T12:00:00", conn=conn)
        pid = tracker.project_create(conn, "proj-a", "프로젝트 가")
        tracker.set_issue_projects(conn, b, [pid])
        tracker.brief_set(conn, pid, f"- #{a} 는 닫았다\n", note=f"#{a} 반영",
                          author="t")
        tracker.milestone_add(conn, pid, f"1차 #{a} 포함", tracker.today_str())
        rid = tracker.merge_req_create(conn, a, "i1-x", f"초록 · [#{b}] 확인")
        tracker.merge_req_mark(conn, rid, "merged", f"cafef00dcafe — #{b}")
        jid = tracker.batch_job_create(conn, "j", "cut-gate-effect", "잡")
        sid = tracker.batch_sched_add(conn, jid, "3", "08:30")
        tracker.batch_mark_run(conn, jid, sid, "08:30", True,
                               f"세션 abcd1234 발사 · #{a}")
        conn.commit()
    finally:
        conn.close()


def _screen(name):
    import batch
    import merge_queue
    import notifications
    import plan
    import projects
    return {
        "/notifications": lambda: notifications.render_page("tok"),
        "/batch": lambda: batch.render_page("tok"),
        "/merge": lambda: merge_queue.render_page("tok", show_all=True),
        "/projects/<key>": lambda: projects.render_project_detail("tok",
                                                                  "proj-a"),
        "/plan": lambda: plan.render_page("tok"),
    }[name]


@pytest.mark.parametrize("path", [
    "/notifications", "/batch", "/merge", "/projects/<key>", "/plan"])
def test_linked_screens_have_no_nested_anchors(path):
    _seed_everything()
    html = _CODE_BLOCK_RE.sub("", _screen(path)())
    assert _NESTED_A_RE.search(html) is None


def test_module_sources_include_plugin_modules_but_not_their_tests():
    """플러그인으로 옮긴 모듈도 그물 안이다(이슈 #929). 플러그인의 tests/ 는 밖이다."""
    paths = [p.replace(os.sep, "/") for p in module_sources()]
    assert any(p.endswith("/plugins/webpush/wpsend.py") for p in paths)
    assert not any(re.search(r"/plugins/[^/]+/tests/", p) for p in paths)
    assert any(p.endswith("/console.py") for p in paths)
