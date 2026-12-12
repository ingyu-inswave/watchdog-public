"""jump — 번호 주소 해석기(이슈 #835). 문법 표, 종류별 존재 확인과 주소, 실패 격리."""
import json
import os
import shutil
import sqlite3
import subprocess

import pytest

import decisions
import jump
import merge_queue
import plugin_registry
import tracker

OK = {
    "#746": [("issue", (746,))],
    "717.23": [("decision", (717, 23))], "#717.23": [("decision", (717, 23))],
    "r709": [("report", (709,))], "R 709": [("report", (709,))],
    "리포트709": [("report", (709,))], "리포트 709": [("report", (709,))],
    "q581": [("merge", (581,))], "큐 581": [("merge", (581,))],
    "머지 581": [("merge", (581,))], "머지큐 581": [("merge", (581,))],
    "머지 큐581": [("merge", (581,))],
    "m48": [("meeting", (48,))], "M48": [("meeting", (48,))],
    "회의 48": [("meeting", (48,))], "회의록48": [("meeting", (48,))],
    "  m48 ": [("meeting", (48,))],
}
BAD = ("#12a", "1.2.3", "r", "q", "1234567890", "#1234567890", "", None, "#",
       "m 4 8", "７４６", "issue 5", "717.", ".23", "r709x", "#746\n#747")


@pytest.mark.parametrize("text,want", sorted(OK.items()))
def test_explicit_shapes(text, want):
    assert jump.parse(text) == want
    assert jump.is_explicit(text)


def test_bare_number_is_every_kind_but_decision_in_order():
    assert jump.parse("746") == [(k, (746,)) for k in
                                 ("issue", "report", "merge", "meeting")]
    assert not jump.is_explicit("746")


@pytest.mark.parametrize("text", BAD)
def test_rejected_shapes(text):
    assert jump.parse(text) == []
    assert not jump.is_explicit(text)


def test_decision_shape_agrees_with_parse_addr():
    for text in ("717.23", "#717.23"):
        assert decisions.parse_addr(text) == jump.parse(text)[0][1]


def test_state_labels_match_their_owners():
    assert jump.MERGE_STATE == {k: v[1] for k, v in merge_queue._STATE_PILL.items()}
    assert set(jump.DECISION_STATE) == set(tracker.DECISION_STATES)
    for k, v in decisions._DECISION_STATE_KO.items():
        assert jump.DECISION_STATE[k] == v


class _FakeMeetings:
    """회의록 번호 제공자 자리(`meeting_jump`)의 가짜(판 E) — 핵심 jump 가 자리를 거쳐 부르는지만 잰다.
    진짜 회의록 갈래(번호 → 메타, 깨진 메타)는 meetings 플러그인의 `test_core_slots.py` 가 잰다."""

    def __init__(self):
        self.rows = {}

    def find(self, n):
        return self.rows.get(n)


_MID = "20261012-090000"


@pytest.fixture()
def seeded(monkeypatch):
    meet = _FakeMeetings()
    meet.rows[1] = ("주간 회의", "회의록 · 2026-10-12 09:00", f"/meetings/{_MID}")
    monkeypatch.setitem(plugin_registry.PROVIDERS, "meeting_jump", meet)
    c = tracker.connect()
    iid = tracker.create(c, "번호로 갈 이슈", size="S")
    idea = tracker.create(c, "머릿속 조각", kind="idea")
    did = tracker.add_decision(c, iid, title="무엇을 고를까", body="b")
    rid = tracker.add_report(c, iid, "결과 리포트 하나", 10)
    qid = tracker.merge_req_create(c, iid, "i1-x", "초록", repo="claude")
    yield {"c": c, "iid": iid, "idea": idea, "did": did, "rid": rid, "qid": qid,
           "mid": _MID, "mno": 1, "meet": meet}
    c.close()


def test_each_kind_resolves_to_its_screen(seeded):
    s, c = seeded, seeded["c"]
    assert jump.resolve(c, f"#{s['iid']}") == [jump.Target(
        "issue", f"#{s['iid']}", "번호로 갈 이슈", "이슈 · 열림", f"/issues/{s['iid']}")]
    assert jump.resolve(c, f"{s['iid']}.1") == [jump.Target(
        "decision", f"{s['iid']}.1", "무엇을 고를까", "결정 · 대기",
        f"/decisions?d={s['did']}")]
    assert jump.resolve(c, f"r{s['rid']}") == [jump.Target(
        "report", f"리포트 {s['rid']}", "결과 리포트 하나", f"리포트 · #{s['iid']}",
        f"/issues/{s['iid']}/report/{s['rid']}")]
    assert jump.resolve(c, f"q{s['qid']}") == [jump.Target(
        "merge", f"큐 {s['qid']}", "i1-x → main", "머지 큐 · 승인 대기",
        f"/merge?all=1&at={s['qid']}#mq{s['qid']}")]
    assert jump.resolve(c, f"m{s['mno']}") == [jump.Target(
        "meeting", f"M{s['mno']}", "주간 회의", "회의록 · 2026-10-12 09:00",
        f"/meetings/{s['mid']}")]


def test_closed_decision_opens_with_the_all_filter(seeded):
    s, c = seeded, seeded["c"]
    c.execute("UPDATE issue_decision SET state='answered' WHERE id=?", (s["did"],))
    c.commit()
    t = jump.resolve(c, f"{s['iid']}.1")[0]
    assert t.href == f"/decisions?f=all&d={s['did']}"
    assert t.detail == "결정 · 답함"


def test_inbox_idea_is_not_a_target(seeded):
    assert jump.resolve(seeded["c"], f"#{seeded['idea']}") == []


def test_archived_issue_is_still_a_target(seeded):
    s, c = seeded, seeded["c"]
    c.execute("UPDATE issue SET archived_until='2999-01-01' WHERE id=?", (s["iid"],))
    c.commit()
    assert [t.kind for t in jump.resolve(c, f"#{s['iid']}")] == ["issue"]


def test_bare_number_lists_existing_kinds_in_order(seeded):
    s, c = seeded, seeded["c"]
    assert s["iid"] == s["rid"] == s["qid"] == s["mno"] == 1   # 새 DB 의 첫 행들
    assert [t.kind for t in jump.resolve(c, "1")] == ["issue", "report", "merge", "meeting"]
    assert jump.resolve(c, "99999") == []


def test_unique_is_explicit_and_existing_only(seeded):
    c = seeded["c"]
    assert jump.unique(c, "#1").href == "/issues/1"
    assert jump.unique(c, "1") is None            # 맨숫자는 곧장 가지 않는다
    assert jump.unique(c, "#99999") is None       # 없는 번호
    assert jump.unique(c, "hello") is None


def test_one_broken_kind_does_not_hide_the_rest(seeded, monkeypatch):
    c = seeded["c"]
    seeded["meet"].rows.clear()                                 # 회의록 없음
    assert [t.kind for t in jump.resolve(c, "1")] == ["issue", "report", "merge"]
    c.execute("DROP TABLE issue_report")                         # 테이블 오류
    assert [t.kind for t in jump.resolve(c, "1")] == ["issue", "merge"]

    def _boom(n):
        raise OSError("디스크")
    monkeypatch.setattr(seeded["meet"], "find", _boom)
    assert [t.kind for t in jump.resolve(c, "1")] == ["issue", "merge"]


def test_jump_without_meeting_provider_skips_meeting_numbers(seeded, monkeypatch):
    """meetings 플러그인을 끄면(제공자 없음) 회의록 문법은 그대로 읽히지만 후보는 없다(판 E)."""
    c = seeded["c"]
    assert [t.kind for t in jump.resolve(c, "m1")] == ["meeting"]     # 자리에 있으면 그것이 찾는다
    monkeypatch.delitem(plugin_registry.PROVIDERS, "meeting_jump")
    assert jump.parse("m1") == [("meeting", (1,))]
    assert jump.resolve(c, "m1") == []
    assert [t.kind for t in jump.resolve(c, "1")] == ["issue", "report", "merge"]
    assert jump.unique(c, "m1") is None


def test_lookup_opens_its_own_connection(seeded, monkeypatch):
    targets, uniq = jump.lookup("#1")
    assert uniq is not None and uniq.href == "/issues/1" and targets == [uniq]
    targets, uniq = jump.lookup("1")
    assert uniq is None and len(targets) == 4
    assert jump.lookup("hello") == ([], None)

    def _down():
        raise sqlite3.OperationalError("잠김")
    monkeypatch.setattr(tracker, "connect", _down)
    assert jump.lookup("#1") == ([], None)

    def _no_dir():
        raise OSError("디렉터리를 못 만든다")
    monkeypatch.setattr(tracker, "connect", _no_dir)
    assert jump.lookup("#1") == ([], None)


def test_lookup_and_unique_share_one_decision(seeded, monkeypatch):
    """곧장 이동의 판정은 jump._direct 한 식이다 — lookup 과 unique 가 같이 따른다."""
    c = seeded["c"]
    assert jump.lookup("#1")[1] == jump.unique(c, "#1") is not None
    monkeypatch.setattr(jump, "_direct", lambda targets, text: None)
    assert jump.lookup("#1")[1] is None and jump.unique(c, "#1") is None
    assert jump.lookup("#1")[0]                    # 후보 목록은 그대로다


def test_card_html_escapes_and_is_empty_for_nothing():
    assert jump.card_html([]) == ""
    html = jump.card_html([jump.Target("issue", "#1", "<b>제목</b>", "이슈 · 열림",
                                       "/issues/1")])
    assert html.startswith('<div class="card" id="jump">')
    assert "&lt;b&gt;제목&lt;/b&gt;" in html and "<b>제목" not in html
    assert '<a class="row" href="/issues/1">' in html and "#1 " in html


def test_go_covers_the_four_cases(seeded):
    assert jump.go("#1") == (302, "", "/issues/1")
    code, body, loc = jump.go("1")
    assert code == 200 and loc is None and 'id="jump"' in body
    code, body, loc = jump.go("#99999")
    assert code == 404 and loc is None and "없는 번호다" in body
    assert "/search?q=%2399999" in body
    assert jump.go("주간 회의") == (302, "", "/search?q=%EC%A3%BC%EA%B0%84%20%ED%9A%8C%EC%9D%98")
    assert jump.go("") == (302, "", "/search?q=")
    assert jump.go(None) == (302, "", "/search?q=")


def test_go_with_a_single_bare_candidate_redirects(seeded):
    c = seeded["c"]
    second = tracker.create(c, "둘째 이슈", size="S")
    assert jump.go(str(second)) == (302, "", f"/issues/{second}")


def test_go_never_echoes_raw_input_into_location(seeded):
    code, _body, loc = jump.go("x\r\nSet-Cookie: a=b<script>")
    assert code == 302 and "\r" not in loc and "\n" not in loc and "<" not in loc
    assert loc.startswith("/search?q=x%0D%0ASet-Cookie")


def test_palette_patterns_read_the_same_in_both_engines():
    """서버가 준 원문을 노드가 컴파일해도 파이썬과 같은 입력을 받는다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — 팔레트 패턴의 두 엔진 비교를 건너뛴다")
    pp = jump.palette_patterns()
    assert len(pp) == 5 and all(set(p) == {"re", "name"} for p in pp)
    assert not any(p["re"] == dict((k, s) for k, s, _l in jump.PATTERNS)["issue"]
                   for p in pp)                    # 이슈 꼴은 팔레트의 기존 빠른 길 몫
    inputs = [t.strip() for t in OK] + ["746"] + [t for t in BAD if t]
    js = ("const ps=%s,ins=%s,out={};for(const t of ins){out[t]=null;"
          "for(const p of ps){const m=new RegExp(p.re,'i').exec(t);"
          "if(m){out[t]=p.name.replace('{0}',m[1]||'').replace('{1}',m[2]||'');break;}}}"
          "console.log(JSON.stringify(out));" % (json.dumps(pp), json.dumps(inputs)))
    got = json.loads(subprocess.run([node, "-e", js], capture_output=True,
                                    text=True, check=True).stdout)
    for text, name in got.items():
        kinds = [k for k, _n in jump.parse(text)]
        if kinds == ["issue"]:
            assert name is None, text
        else:
            assert (name is not None) == bool(kinds), (text, name)
    assert got["717.23"] == "717.23 열기" and got["#717.23"] == "717.23 열기"
    assert got["리포트709"] == "리포트 709 열기" and got["머지큐 581"] == "큐 581 열기"
    assert got["M48"] == "M48 열기" and got["746"] == "746 번호로 가기"
