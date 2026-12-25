"""이슈 #1080 — 상세 사이드바 설정 블록의 한 칸 저장(`issues.handle_set`).

편집 저장(`handle_update`)은 폼의 전 칸을 다시 쓰므로, 한 칸짜리 폼이 그 길로 가면 안 실린
제목·본문·태그가 빈 값으로 덮인다. 이 표는 그 계약 차이를 지킨다. 완료 전이의 선행 해제는
`test_done_facts.SITES` 의 handle_set 행이 잰다.

폼은 콘솔과 같은 길(`urllib.parse.parse_qs`, 빈 값은 떨어진다)로 만든다 — 사전을 손으로 지으면
비운 칸이 「안 실린 칸」이 되는 실제 결함(최종 리뷰 I-1)을 못 본다.
"""
import json
import re
from urllib.parse import parse_qs, urlencode

import pytest

import console
import issues
import team_fixture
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


# ── `fmt=json` 과 되돌리기(이슈 #2309) ────────────────────────────────

def _post(iid, pairs):
    code, body, loc = issues.handle_set(iid, parse_qs(urlencode(list(pairs) + [("fmt", "json")])))
    assert loc == ""
    return code, json.loads(body)


def _pick(iid, names, **kv):
    """고른 칸 하나를 화면처럼 보낸다."""
    pairs = [("back", "/issues")] + [("set", n) for n in names]
    for k, v in kv.items():
        pairs += [(k, x) for x in (v if isinstance(v, list) else [v])]
    return _post(iid, pairs)


def _undo(iid, undo):
    """답의 `undo` 를 그대로 되보낸다 — 값은 모두 글이다."""
    assert all(isinstance(v, str) for v in undo.values()), undo
    return _post(iid, undo.items())


@pytest.mark.parametrize("names,kv,said,back", [
    (["prio"], {"prio": "high"}, "우선순위를 높음으로 바꿨다", "우선순위를 보통으로 되돌렸다"),
    (["size"], {"size": "L"}, "크기를 L 이틀+ 로 바꿨다", "크기를 M 하루로 되돌렸다"),
    (["kind", "maint"], {"kind": "normal", "maint": "1"}, "유지보수 표기를 유지보수로 바꿨다", "유지보수 표기를 일반으로 되돌렸다"),
    (["owner"], {"owner": ""}, "담당을 미정으로 바꿨다", "담당을 직접으로 되돌렸다"),
    (["tags"], {"tags": ""}, "태그를 없음으로 바꿨다", "태그를 a, b 로 되돌렸다"),
    (["due", "promised"], {"due": "", "promised": "2026-11-06"}, "마감을 없음으로, 약속일을 2026-11-06 으로 바꿨다",
     "마감을 2026-11-01 로, 약속일을 2026-11-05 로 되돌렸다")])
def test_json_save_says_what_changed_and_undo_puts_it_back(conn, names, kv, said, back):
    iid = _issue(conn)
    before = {k: v for k, v in tracker.get(conn, iid).items() if k != "updated"}
    code, got = _pick(iid, names, **kv)
    assert (code, got["ok"], got["said"]) == (200, True, said)
    assert tracker.get(conn, iid) | {"updated": ""} != before | {"updated": ""}
    code, again = _undo(iid, got["undo"])
    assert (code, again) == (200, {"ok": True, "said": back, "undo": None})
    assert {k: v for k, v in tracker.get(conn, iid).items() if k != "updated"} == before


def test_json_without_a_change_has_nothing_to_undo(conn):
    iid = _issue(conn)
    assert _pick(iid, ["prio"], prio="normal") == (200, {"ok": True, "said": "바뀐 것이 없다", "undo": None})


def test_json_refusal_says_why_and_writes_nothing(conn):
    iid = _issue(conn)
    before = tracker.get(conn, iid)
    for names, kv, why in ((["prio"], {"prio": "urgent!!"}, "저장하지 못했다"), ([], {"prio": "high"}, "바꿀 칸이 없다"),
                           (["projects"], {"project_ids": ["987654"]}, "저장하지 못했다"),
                           (["assignee"], {"assignee": "x"}, "담당을 바꾸지 않았다")):
        code, got = _pick(iid, names, **kv)
        assert code == 400 and got["ok"] is False and got["said"].startswith(why + " — "), got
    assert _pick(999999, ["prio"], prio="high")[0] == 404
    assert tracker.get(conn, iid) == before


def test_undo_never_overwrites_what_someone_else_wrote(conn):
    """되돌리기 전에 다른 세션이 같은 칸을 또 바꿨으면 409 이고 그 값이 남는다. 다른 칸을 바꾼 것은 상관없다."""
    iid = _issue(conn)
    undo = _pick(iid, ["prio"], prio="high")[1]["undo"]
    tracker.update(conn, iid, prio="low")
    before = tracker.get(conn, iid)
    code, got = _undo(iid, undo)
    assert code == 409 and got == {"ok": False, "said": "그새 바뀌었다 — 지금은 우선순위 「낮음」이다. 아무것도 바꾸지 않았다.",
                                  "now": {"vals": {"prio": "low"}, "word": "낮음", "same": False}}
    assert tracker.get(conn, iid) == before
    undo = _pick(iid, ["prio"], prio="high")[1]["undo"]
    tracker.update(conn, iid, size="L")
    assert _undo(iid, undo)[0] == 200
    assert (tracker.get(conn, iid)["prio"], tracker.get(conn, iid)["size"]) == ("low", "L")


def _seen(iid, names, seen, **kv):
    """`seen` 을 실은 첫 저장 — 화면이 그릴 때의 값(이름별 JSON 글)이다."""
    return _pick(iid, names, seen=json.dumps(seen, ensure_ascii=False), **kv)


def test_seen_that_still_holds_saves_and_offers_undo(conn):
    iid = _issue(conn)
    code, got = _seen(iid, ["prio"], {"prio": "normal"}, prio="high")
    assert code == 200 and got["undo"] == {"set": "prio", "prio": "normal", "was": '{"prio": "high"}'}
    assert tracker.get(conn, iid)["prio"] == "high"


@pytest.mark.parametrize("theirs,word,same", [("low", "낮음", False), ("high", "높음", True)])
def test_seen_that_no_longer_holds_writes_nothing(conn, theirs, word, same):
    """그새 남이 바꿨으면 안 덮는다. 남이 고른 값이 내가 고른 값이면 `same` 이다."""
    iid = _issue(conn)
    tracker.update(conn, iid, prio=theirs)
    before = tracker.get(conn, iid)
    code, got = _seen(iid, ["prio"], {"prio": "normal"}, prio="high")
    assert code == 409 and got["ok"] is False and "undo" not in got
    assert got["said"] == f"그새 바뀌었다 — 지금은 우선순위 「{word}」이다. 아무것도 바꾸지 않았다."
    assert got["now"] == {"vals": {"prio": theirs}, "word": word, "same": same}
    assert tracker.get(conn, iid) == before


def test_seen_compares_projects(conn):
    iid = _issue(conn)
    a, b = (tracker.project_create(conn, k, k) for k in ("pa", "pb"))
    assert tracker.set_issue_projects(conn, iid, [a])
    code, got = _seen(iid, ["projects"], {"projects": ""}, project_ids=[str(b)])
    assert code == 409 and got["now"] == {"vals": {"projects": str(a)}, "word": "pa", "same": False}
    code, got = _seen(iid, ["projects"], {"projects": ""}, project_ids=[str(a)])
    assert code == 409 and got["now"]["same"] is True
    assert _seen(iid, ["projects"], {"projects": str(a)}, project_ids=[f"{b},{a}"])[0] == 200
    assert {p["id"] for p in tracker.projects_of_issue(conn, iid)} == {a, b}


@pytest.mark.parametrize("theirs,mine,word", [
    ({"kind": "urgent"}, {"kind": "dated"}, "긴급"), ({"maint": 1}, {"kind": "urgent"}, "일반 · 유지보수"),
    ({"kind": "urgent", "maint": 1}, {"kind": "dated"}, "긴급 · 유지보수")])
def test_seen_of_kind_reads_like_the_row(conn, theirs, mine, word):
    """부류와 유지보수 표기를 함께 견주지만 글은 화면의 부류 값 그대로다 — 「일반 · 일반」처럼 두 값이 안 갈리면 안 된다."""
    iid = _issue(conn)
    tracker.update(conn, iid, **theirs)
    code, got = _seen(iid, list(mine), {"kind": "normal", "maint": "0"}, **mine)
    assert code == 409 and got["now"]["word"] == word


def test_undo_of_the_maint_mark_names_the_whole_kind(conn):
    """표기만 되돌리다 막혀도 부류 칸에 설 글을 준다."""
    iid = _issue(conn)
    tracker.update(conn, iid, kind="urgent")
    undo = _pick(iid, ["maint"], maint="1")[1]["undo"]
    tracker.update(conn, iid, maint=0)
    assert _undo(iid, undo)[1]["now"]["word"] == "긴급"


def test_seen_compares_both_dates(conn):
    iid = _issue(conn)
    old = {"due": "2026-11-01", "promised": "2026-11-05"}
    tracker.update(conn, iid, promised="2026-11-09")
    code, got = _seen(iid, ["due", "promised"], old, due="2026-11-02", promised="2026-11-05")
    now = {"due": "2026-11-01", "promised": "2026-11-09"}
    assert code == 409 and got["now"] == {"vals": now, "word": "마감 2026-11-01 · 약속일 2026-11-09", "same": False}
    assert _seen(iid, ["due", "promised"], old, **now)[1]["now"]["same"] is True
    assert tracker.get(conn, iid)["due"] == "2026-11-01"
    assert _seen(iid, ["due", "promised"], now, due="2026-11-02", promised="")[0] == 200


@pytest.mark.parametrize("pairs", [
    [("seen", "x")], [("seen", "[]")], [("seen", "{}")], [("seen", '{"title": "제목 그대로"}')],
    [("seen", '{"state": "open"}')], [("seen", '{"prio": 1}')],
    [("seen", '{"prio": "normal"}'), ("was", '{"prio": "normal"}')]])
def test_a_broken_seen_is_refused(conn, pairs):
    iid = _issue(conn)
    code, got = _post(iid, [("set", "prio"), ("prio", "high"), *pairs])
    assert code == 400 and got["ok"] is False and "now" not in got
    assert tracker.get(conn, iid)["prio"] == "normal"


def test_the_plain_form_does_not_read_seen(conn):
    iid = _issue(conn)
    code, _, loc = _set(iid, ["prio"], prio="high", seen='{"prio": "low"}')
    assert code == 200 and loc and tracker.get(conn, iid)["prio"] == "high"


def test_undo_with_a_broken_guard_is_refused(conn):
    iid = _issue(conn)
    for was in ("x", "[]", '{"title": "제목 그대로"}'):
        code, got = _post(iid, [("set", "prio"), ("prio", "high"), ("was", was)])
        assert code == 400 and got["ok"] is False, was
    assert tracker.get(conn, iid)["prio"] == "normal"


def test_undo_restores_projects_and_the_schedule_links_they_dropped(conn):
    """프로젝트를 빼면 그 프로젝트의 일정 연결도 함께 걷힌다 — 되돌리면 둘 다 돌아온다."""
    iid = _issue(conn)
    a, b = (tracker.project_create(conn, k, k) for k in ("pa", "pb"))
    ms = tracker.milestone_add(conn, a, "시연", "2026-12-20")
    assert tracker.set_issue_projects(conn, iid, [a, b]) and tracker.set_issue_milestones(conn, iid, [ms])
    links = lambda: ({p["id"] for p in tracker.projects_of_issue(conn, iid)}, [m["id"] for m in tracker.milestones_of_issue(conn, iid)])  # noqa: E731
    code, got = _pick(iid, ["projects"], project_ids=[str(b)])
    assert code == 200 and got["said"] == "프로젝트를 pb 로 바꿨다" and links() == ({b}, [])
    assert _undo(iid, got["undo"])[1]["ok"] and links() == ({a, b}, [ms])
    undo = _pick(iid, ["projects"])[1]["undo"]                               # 모두 뺀 것도
    assert links() == (set(), []) and _undo(iid, undo)[1]["ok"] and links() == ({a, b}, [ms])
    undo = _pick(iid, ["projects"])[1]["undo"]
    assert tracker.set_issue_projects(conn, iid, [b])                        # 그새 다른 세션이 달았다
    assert _undo(iid, undo)[0] == 409 and links() == ({b}, [])


def test_undo_of_owner_clears_the_assignee_it_filled_and_brings_the_hint_back(conn, monkeypatch):
    """사람이 맡는 방식을 정하면 빈 팀 담당이 함께 채워지고 담당 제안이 지워진다 — 되돌리면 둘 다 앞 값이다."""
    team_fixture.joined(conn)
    conn.execute("INSERT INTO team_person(login, disabled, updated) VALUES('alice', 0, '2026-12-05T10:00:00')")
    conn.commit()
    team_fixture.team_issue(conn, 150, title="팀 일", size="S", assignee="")
    conn.execute("UPDATE issue SET owner_hint='claude' WHERE id=150")
    conn.commit()
    tracker.set_src("web", "POST /시험", session="")
    try:
        code, got = _pick(150, ["owner"], owner="claude")
        row = tracker.get(conn, 150)
        assert (row["owner"], row["assignee"], row["owner_hint"]) == ("claude", "alice", "")
        assert got["said"] == "담당을 클로드로, 팀 담당을 alice 로 바꿨다"
        assert _undo(150, got["undo"])[1]["said"] == "담당을 미정으로, 팀 담당을 없음으로 되돌렸다"
    finally:
        tracker.clear_src()
    row = tracker.get(conn, 150)
    assert (row["owner"], row["assignee"], row["owner_hint"]) == ("", "", "claude")


def test_undo_of_owner_does_not_fill_an_assignee_that_was_blank(conn):
    """담당을 비웠다가 되돌리는 저장도 「담당을 정한 것」이다 — 비어 있던 팀 담당이 새로 채워지면 안 된다."""
    team_fixture.joined(conn)
    conn.execute("INSERT INTO team_person(login, disabled, updated) VALUES('alice', 0, '2026-12-05T10:00:00')")
    team_fixture.team_issue(conn, 150, title="팀 일", size="S", assignee="")
    conn.execute("UPDATE issue SET owner='me', assignee='' WHERE id=150")
    conn.commit()
    tracker.set_src("web", "POST /시험", session="")
    try:
        got = _pick(150, ["owner"], owner="")[1]
        assert got["said"] == "담당을 미정으로 바꿨다"
        assert _undo(150, got["undo"])[1]["said"] == "담당을 직접으로 되돌렸다"
    finally:
        tracker.clear_src()
    row = tracker.get(conn, 150)
    assert (row["owner"], row["assignee"]) == ("me", "")


def test_size_once_given_is_not_offered_to_be_blank_again(conn):
    """크기는 판정한 뒤 비우지 못한다(이슈 #703) — 못 지킬 되돌리기를 내밀지 않는다."""
    iid = _issue(conn)
    conn.execute("UPDATE issue SET size=NULL WHERE id=?", (iid,))
    conn.commit()
    assert _pick(iid, ["size"], size="S")[1] == {"ok": True, "said": "크기를 S 반나절로 바꿨다", "undo": None}


def test_json_close_asks_for_the_warning_page(conn):
    iid = _issue(conn)
    ask = "[결정 필요] [판 밖 등록] 다른 화면도 깨졌다 — 1) 지금 등록 2) 기록만 남긴다 · 기본값(답 없으면): 2"
    issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, ask), ask)
    assert _pick(iid, ["state"], state="done") == (200, {
        "ok": False, "page": True, "asks": {"n": 1, "title": "[판 밖 등록] 다른 화면도 깨졌다"}})
    assert tracker.get(conn, iid)["state"] == "open"


def test_every_settings_row_can_be_redrawn_alone(conn):
    """고른 뒤 그 줄의 값과 폼만 다시 그린다(`data-rk-part`) — 칸마다 이름이 있다."""
    iid = _issue(conn)
    tracker.project_create(conn, "p2309", "칸이 그려지게")
    block, _ = _kv_forms(_detail(iid))
    for key in ("state", "prio", "size", "kind", "owner", "tags", "proj", "dates"):
        assert block.count(f'<span class="v" data-rk-part="{key}-v">') == 1, key
        assert len(re.findall(rf'<form class="kvform"[^>]* data-rk-part="{key}" data-draft="issue-set:{iid}:{key}">', block)) == 1, key
