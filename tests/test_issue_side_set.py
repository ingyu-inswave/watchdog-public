"""이슈 #1080 — 상세 사이드바 설정 블록의 한 칸 저장(`issues.handle_set`).

편집 저장(`handle_update`)은 폼의 전 칸을 다시 쓰므로, 한 칸짜리 폼이 그 길로 가면 안 실린
제목·본문·태그가 빈 값으로 덮인다. 이 표는 그 계약 차이를 지킨다. 완료 전이의 선행 해제는
`test_done_facts.SITES` 의 handle_set 행이 잰다.

폼은 콘솔과 같은 길(`urllib.parse.parse_qs`, 빈 값은 떨어진다)로 만든다 — 사전을 손으로 지으면
비운 칸이 「안 실린 칸」이 되는 실제 결함(최종 리뷰 I-1)을 못 본다.
"""
import re
from urllib.parse import parse_qs, urlencode

import console
import issues
import tracker

TOK = "tok"


def _issue(conn):
    iid = tracker.create(conn, "제목 그대로", size="M", body="본문 그대로")
    tracker.update(conn, iid, tags="a,b", prio="normal", owner="me",
                   due="2026-11-01", promised="2026-11-05")
    return iid


def _set(iid, names, **kv):
    """`set` 이름들과 칸 값을 브라우저처럼 인코딩해 콘솔의 parse_qs 로 되읽는다."""
    pairs = [("back", "/issues")] + [("set", n) for n in names]
    for k, v in kv.items():
        pairs += [(k, x) for x in (v if isinstance(v, list) else [v])]
    return issues.handle_set(iid, parse_qs(urlencode(pairs)))


def test_only_the_named_field_changes(conn):
    iid = _issue(conn)
    code, body, loc = _set(iid, ["prio"], prio="high")
    assert (code, body) == (200, "") and loc
    row = tracker.get(conn, iid)
    assert row["prio"] == "high"
    assert (row["title"], row["body"], row["tags"]) == ("제목 그대로", "본문 그대로", "a,b")
    assert (row["size"], row["state"], row["owner"], row["due"]) == ("M", "open", "me", "2026-11-01")


def test_clearing_an_optional_field_saves_blank(conn):
    """비운 마감·태그·담당은 지워진다 — 브라우저는 빈 칸을 안 보내도 `set` 이름은 남는다."""
    iid = _issue(conn)
    code, body, _ = _set(iid, ["due", "promised"], due="", promised="2026-11-05")
    assert (code, body) == (200, "")
    row = tracker.get(conn, iid)
    assert not row["due"] and row["promised"] == "2026-11-05"
    assert _set(iid, ["tags"], tags="")[:2] == (200, "")
    assert not tracker.get(conn, iid)["tags"]
    assert _set(iid, ["owner"], owner="")[:2] == (200, "")
    assert not tracker.get(conn, iid)["owner"]


def test_blank_required_field_or_value_outside_the_allow_list_is_a_screen(conn):
    iid = _issue(conn)
    for names, kv in ((["prio"], {"prio": "urgent!!"}), (["prio"], {"prio": ""}),
                      (["state"], {"state": ""})):
        code, body, loc = _set(iid, names, **kv)
        assert code == 200 and loc == "" and "저장하지 못했다" in body, (names, kv)
    row = tracker.get(conn, iid)
    assert (row["prio"], row["state"]) == ("normal", "open")


def test_form_without_set_names_is_400(conn):
    iid = _issue(conn)
    code, body, _ = _set(iid, [], prio="high")          # 칸 키만 있고 이름이 없다
    assert code == 400 and "바꿀 칸이 없다" in body
    assert tracker.get(conn, iid)["prio"] == "normal"
    assert _set(iid, ["title"], title="바꾸면 안 된다")[0] == 400   # 허용 밖 이름
    assert tracker.get(conn, iid)["title"] == "제목 그대로"


def test_missing_issue_is_404(conn):
    assert _set(999999, ["prio"], prio="high")[0] == 404


def test_projects_change_only_when_named(conn):
    iid = _issue(conn)
    pid = tracker.project_create(conn, "p1080", "판 4 프로젝트")
    assert tracker.set_issue_projects(conn, iid, [pid])
    linked = lambda: [p["id"] for p in tracker.projects_of_issue(conn, iid)]  # noqa: E731
    assert _set(iid, ["prio"], prio="low")[0] == 200           # 다른 칸만 — 연결 그대로
    assert linked() == [pid]
    code, body, loc = _set(iid, ["projects"])                  # 체크 전부 해제
    assert (code, body) == (200, "") and loc
    assert linked() == []
    assert _set(iid, ["projects"], project_ids=[str(pid)])[0] == 200
    assert linked() == [pid]
    code, body, _ = _set(iid, ["projects"], project_ids=["987654"])   # 없는 프로젝트
    assert code == 200 and "저장하지 못했다" in body
    assert linked() == [pid]


def test_route_reaches_handle_set():
    assert console.parse_issue_path("/issues/7/set") == (7, "set")
    assert console.ISSUE_FORM_ACTIONS["set"] == "handle_set"
    assert callable(getattr(issues, console.ISSUE_FORM_ACTIONS["set"]))


def _detail(iid):
    code, html = issues.render_issue_detail(TOK, iid, agents=[])
    assert code == 200
    return html


def _kv_forms(html):
    start = html.index('id="iset"')
    block = html[start:html.index("</aside>", start)]          # 설정 블록은 사이드바 안
    return block, re.findall(r'data-keep="iset-(\w+)".*?</form>', block, flags=re.S)


def test_sidebar_forms_post_to_set_and_name_their_fields(conn):
    """설정 블록의 폼은 /set 으로 가고, 폼마다 저장할 칸을 `set` 으로 이름 댄다. 저장소는 태그열을 통째로 안 쓰는 제 길로 간다(#20028)."""
    iid = _issue(conn)
    tracker.project_create(conn, "p1080b", "칸이 그려지게")
    block, forms = _kv_forms(_detail(iid))
    assert block.count(f'action="/issues/{iid}/repo"') == 1
    assert f'action="/issues/{iid}/set"' in block and f'action="/issues/{iid}"' not in block
    for name in ("title", "body"):
        assert f'name="{name}"' not in block
    want = {"state": ["state"], "prio": ["prio"], "size": ["size"], "kind": ["kind", "maint"],
            "owner": ["owner"], "repo": [], "tags": ["tags"], "proj": ["projects"], "dates": ["due", "promised"]}
    got = {}
    for f in re.finditer(r'data-keep="iset-(\w+)"(.*?)</form>', block, flags=re.S):
        got[f.group(1)] = re.findall(r'name="set" value="(\w+)"', f.group(2))
    assert got == want


def test_followup_form_lives_once_in_the_composer_second_tab(conn):
    iid = _issue(conn)
    html = _detail(iid)
    act = f'action="/issues/{iid}/followup"'
    assert html.count(act) == 1
    tab = html.index('<div class="cpane cp2 cp-follow"')
    assert html.find(act, tab) > tab
