"""규칙 화면의 맡기기 알맹이(이슈 #20293 판 2) — 표지·제목·본문·주인. 가짜 홈·가짜 저장소(판 1 `world`)."""
import pytest

import repos
import rules
import rules_fix
import scope
import tracker
from test_rules import LIM, world, _git, _repo  # noqa: F401


def _cc(world):
    """가짜 홈 `~/.claude` 는 판 1 `world` 가 등록 저장소 `cc` 로 둔다(`tests/test_rules.py:63`)."""
    return "cc"


def _refused(fn, code):
    with pytest.raises(rules_fix.Refuse) as e:
        fn()
    assert e.value.code == code
    return e.value


def test_marker_round_trip_quotes_spaces():
    m = rules_fix.marker("fix", "~/git/a b/CLAUDE.md", "link")
    assert m == "<!-- rules:fix path=~/git/a%20b/CLAUDE.md problem=link -->"
    assert rules_fix.parse_marker(m + "\n본문") == ("fix", "~/git/a b/CLAUDE.md", "link")
    assert rules_fix.parse_marker(rules_fix.marker("add", "~/x", "")) == ("add", "~/x", "")
    assert rules_fix.parse_marker("앞 글\n" + m) is None                 # 첫 줄만 본다
    assert rules_fix.parse_marker(None) is None and rules_fix.parse_marker("") is None


def test_prefill_texts_follow_design_table(world):
    got = rules.measure("bb", lim=LIM)
    over = next(p for p in got["repo"]["problems"] if p["kind"] == "over")
    row = next(r for L in got["repo"]["layers"] for r in L["rows"] if r["path"] == over["path"])
    assert rules_fix.prefill(over, row, got["repo"], LIM) == (
        f"{over['path']} 이 12,001/12,000자다. 의미 단위로 SOT 를 나눠 상한 밑으로 줄인다.")
    near = {"kind": "near", "id": "near:bb"}
    assert rules_fix.prefill(near, None, got["repo"], LIM) == ""
    assert rules_fix.prefill(None, row, got["repo"], LIM) == ""


def test_prefill_other_kinds():
    part = {"key": "zz", "name": "제트"}
    link = {"kind": "link", "id": "link:~/a/CLAUDE.md:3:x.md", "path": "~/a/CLAUDE.md", "fixpath": "~/a/CLAUDE.md",
            "line": 3, "target": "~/a/x.md"}
    assert rules_fix.prefill(link, {}, part, LIM) == "~/a/CLAUDE.md 3행 링크 ~/a/x.md 이 없다. 옮긴 자리를 찾아 고치거나 링크를 걷는다."
    memidx = {"kind": "memidx", "id": "memidx:~/m/MEMORY.md", "path": "~/m/MEMORY.md"}
    row = {"chars": 25003, "lost": [{"line": 201}, {"line": 202}]}
    assert rules_fix.prefill(memidx, row, part, LIM) == (
        "목차가 25,003자(UTF-16)라 끝 2줄이 안 실린다. 닫힌 항목을 MEMORY-archive.md 로 옮겨 70% 밑으로 줄인다.")
    orphan = {"kind": "orphan", "id": "orphan:~/m", "fixpath": "~/m", "orphans": ["a.md", "b.md"]}
    assert rules_fix.prefill(orphan, None, part, LIM) == "목차에 없는 메모리 2개를 목차에 걸거나 지운다.\n- a.md\n- b.md"
    missing = {"kind": "missing", "id": "missing", "fixpath": "~/a/CLAUDE.md"}
    assert rules_fix.prefill(missing, None, part, LIM) == "제트 에 최상위 저장소 규칙이 없다. 들일 규칙을 정한다."
    unread = {"kind": "missing", "id": "unread:~/a/CLAUDE.md", "path": "~/a/CLAUDE.md"}
    assert rules_fix.prefill(unread, {}, part, LIM) == "~/a/CLAUDE.md 을 읽지 못해 세션에 안 실린다. 끊긴 심링크나 권한을 고친다."
    assert rules_fix.kind_name(unread) == "읽지 못하는 파일" and rules_fix.kind_name(missing) == "빠진 저장소 규칙"
    drift = {"kind": "drift", "id": "drift", "path": "/d/t.md"}
    assert rules_fix.prefill(drift, {}, part, LIM) == "팀 규칙 배포본이 저장소 원문과 다르다. 배포를 다시 한다."
    assert rules_fix.prefill({"kind": "memnear", "id": "memnear:x", "path": "x"}, {}, part, LIM) == ""


def test_scope_of_words(world):
    assert rules_fix.scope_of(scope.ALL) == (True, None)
    assert rules_fix.scope_of(scope.NONE) == (True, repos.NO_REPO)
    assert rules_fix.scope_of(scope.UNDECIDED) == (True, "")
    assert rules_fix.scope_of("bb") == (True, "bb")
    assert rules_fix.scope_of("nope") == (False, None)
    assert rules_fix.scope_of("") == (False, None)


def test_owner_follows_measured_row(world):
    """bb 의 `.claude/CLAUDE.md` 는 가짜 홈 저장소(cc) 파일이다 — 보는 저장소가 bb 여도 이슈는 cc 에."""
    got = rules.measure("bb", lim=LIM)
    top = next(L for L in got["repo"]["layers"] if L["id"] == "repo")["rows"][0]
    part, p, row = rules_fix.find(got, top["path"], "")
    assert p is None and rules_fix.owner_for(got, part, p, row) == _cc(world)
    out = rules_fix.plan("fix", got, path=top["path"], problem="", place="", folder="", text="고쳐라")
    assert out["repo"] == _cc(world) and out["title"] == "규칙 고치기: project-configs/bb/CLAUDE.md"
    assert out["body"].startswith(rules_fix.marker("fix", top["path"], ""))
    assert "## 사람 글\n고쳐라" in out["body"] and rules_fix.HISTORY_LINE in out["body"]
    assert f"- 파일: {top['path']}(주인 홈)" in out["body"]
    assert out["path"] == top["path"] and out["problem"] == ""


def test_fix_problem_body_carries_evidence(world):
    got = rules.measure("bb", lim=LIM)
    over = next(p for p in got["repo"]["problems"] if p["kind"] == "over")
    out = rules_fix.plan("fix", got, path=over["fixpath"], problem="over", place="", folder="", text="줄여라")
    assert out["repo"] == "bb" and out["title"] == "규칙 고치기: src/CLAUDE.md 상한 넘음"
    assert f"- 문제: 상한 넘음 — {over['title']} · {over['sub']}" in out["body"]
    assert out["body"].splitlines()[1] == "규칙 화면에서 맡긴 고치기다."


def test_orphan_and_missing_owners(world):
    got = rules.measure("", lim=LIM)
    orphan = next(p for p in got["common"]["problems"] if p["kind"] == "orphan")
    part, p, row = rules_fix.find(got, orphan["fixpath"], "orphan")
    assert p is orphan and row is None and rules_fix.owner_for(got, part, p, row) == _cc(world)
    out = rules_fix.plan("fix", got, path=orphan["fixpath"], problem="orphan", place="", folder="", text="t")
    assert out["title"] == "규칙 고치기: .claude/memory-global 목차 밖 메모리"
    missing = {"kind": "missing", "id": "missing", "fixpath": "~/git/zz/CLAUDE.md"}
    assert rules_fix.owner_for(got, {"key": "zz"}, missing, None) == "zz"


def test_team_rule_fix_goes_to_source_and_self_repo(world):
    (world["deploy"] / "claude-plugin" / "rules" / "team-rules.md").write_text("다른 팀 규칙\n", encoding="utf-8")
    got = rules.measure("bb", lim=LIM)
    drift = next(p for p in got["common"]["problems"] if p["kind"] == "drift")
    out = rules_fix.plan("fix", got, path=drift["fixpath"], problem="drift", place="", folder="", text="배포")
    assert out["repo"] == "aa"                                              # config.SELF_REPO
    assert out["title"] == "규칙 고치기: claude-plugin/rules/team-rules.md 팀 규칙 배포 어긋남"
    assert f"- 배포본 {drift['path']}" in out["body"]
    part, p, row = rules_fix.find(got, drift["fixpath"], "")              # 파일 줄은 원문 경로로도 찾는다
    assert p is None and row["kind"] == "team"


def test_team_row_marker_uses_source_even_from_deployed_path(world):
    """팀 규칙 파일 줄은 폼이 배포본 경로를 보내도 표지는 원문(`src`) — 문제 표지(drift fixpath)와 같은 경로다."""
    (world["deploy"] / "claude-plugin" / "rules" / "team-rules.md").write_text("다른 팀 규칙\n", encoding="utf-8")
    got = rules.measure("bb", lim=LIM)
    drift = next(p for p in got["common"]["problems"] if p["kind"] == "drift")
    row = next(r for L in got["common"]["layers"] for r in L["rows"] if r["kind"] == "team")
    assert row["path"] != row["src"] and rules_fix.row_fixpath(row) == row["src"] == drift["fixpath"]
    for sent in (row["path"], row["src"]):
        out = rules_fix.plan("fix", got, path=sent, problem="", place="", folder="", text="t")
        assert rules_fix.parse_marker(out["body"]) == ("fix", row["src"], "") and out["path"] == row["src"]
        assert f"- 파일: {row['src']}(주인 " in out["body"]


def test_near_file_row_is_found_through_group(world):
    """near 묶음은 표지 경로가 없다 — 묶음 안 파일 줄 경로와 `problem=near` 로 찾고 표지는 `(줄 경로, near)`(빈 곳 18)."""
    (world["aa"] / "web" / "CLAUDE.md").write_text("가" * 11000, encoding="utf-8")     # 91% — 상한 가까움
    got = rules.measure("aa", lim=LIM)
    near = next(p for p in got["repo"]["problems"] if p["kind"] == "near")
    path = near["paths"][0]
    part, p, row = rules_fix.find(got, path, "near")
    assert part is got["repo"] and p is near and row["path"] == path
    out = rules_fix.plan("fix", got, path=path, problem="near", place="", folder="", text="t")
    assert out["title"].endswith("상한 가까움") and out["title"] == "규칙 고치기: web/CLAUDE.md 상한 가까움"
    assert rules_fix.parse_marker(out["body"]) == ("fix", path, "near") and out["problem"] == "near"
    assert "~/git/aa/CLAUDE.md" not in near["paths"]
    _refused(lambda: rules_fix.plan("fix", got, path="~/git/aa/CLAUDE.md", problem="near", place="", folder="",
                                    text="t"), 404)


def test_add_place_owners(world):
    got = rules.measure("bb", lim=LIM)
    cc = _cc(world)
    assert rules_fix.add_owner(got, "repo") == cc                          # 저장소 규칙 본체가 cc 에 있다
    assert rules_fix.add_owner(got, "sub") == "bb" and rules_fix.add_owner(got, "auto") == "bb"
    assert rules_fix.add_owner(got, "global") == cc
    assert rules_fix.add_owner(got, "memory") == cc                        # 메모리 목차가 없으면 글로벌 주인
    assert rules_fix.add_path(got, "sub", "/web/") == "~/git/bb/web/CLAUDE.md"
    assert rules_fix.add_path(got, "auto", "") == "~/git/bb"
    assert rules_fix.add_path(got, "global", "") == "~/.claude/CLAUDE.md"
    _refused(lambda: rules_fix.add_path(got, "sub", "a/../b"), 400)
    outside = rules.measure("", lim=LIM)
    assert rules_fix.add_owner(outside, "auto") == cc
    assert rules_fix.add_path(outside, "auto", "") == ""
    _refused(lambda: rules_fix.plan("add", outside, path="", problem="", place="sub", folder="x", text="t"), 400)
    _refused(lambda: rules_fix.plan("add", got, path="", problem="", place="moon", folder="", text="t"), 400)


def test_add_plan_title_and_auto_line(world):
    got = rules.measure("bb", lim=LIM)
    text = "  새   규칙은\n" + "가" * 40
    out = rules_fix.plan("add", got, path="", problem="", place="auto", folder="", text=text)
    assert out["title"] == "규칙 추가: " + ("새 규칙은 " + "가" * 40)[:30]
    assert out["repo"] == "bb" and out["path"] == "~/git/bb" and out["problem"] == ""
    assert out["body"].startswith(rules_fix.marker("add", "~/git/bb", ""))
    assert "- 둘 자리: 세션이 정한다 — 재사용 범위 기준 · ~/git/bb" in out["body"]
    assert "다른 저장소 몫이면 그 저장소 이슈로 넘긴다" in out["body"] and "- 보는 저장소: 비비" in out["body"]


def test_fix_unknown_path_is_404(world):
    got = rules.measure("bb", lim=LIM)
    for path, code in (("~/nope.md", 404),):
        _refused(lambda: rules_fix.plan("fix", got, path=path, problem="", place="", folder="", text="t"), code)


def test_fix_outside_registry_is_409(world):
    got = rules.measure("bb", lim=LIM)
    top = next(L for L in got["repo"]["layers"] if L["id"] == "repo")["rows"][0]
    top["owner"] = None
    _refused(lambda: rules_fix.plan("fix", got, path=top["path"], problem="", place="", folder="", text="t"), 409)


def test_audit_lists_loaded_files(world):
    got = rules.measure("aa", lim=LIM)
    files = rules_fix.audit_files(got)
    assert "~/.claude/CLAUDE.md" in files and "~/git/aa/CLAUDE.md" in files and len(files) == len(set(files))
    out = rules_fix.plan("audit", got, path="", problem="", place="", folder="", text=rules_fix.audit_prefill(got))
    assert out["title"] == "규칙 점검: " + got["repo"]["name"] and out["repo"] == "aa"
    assert f"규칙 파일 {len(files)}개를 읽고" in rules_fix.audit_prefill(got)
    assert out["path"] == "~/git/aa" and f"- 점검할 규칙 파일 {len(files)}개:" in out["body"]
    assert "리포트만 내고 규칙 파일을 고치지 않는다." in out["body"]


def test_audit_outside_goes_to_global_owner(world):
    got = rules.measure("", lim=LIM)
    out = rules_fix.plan("audit", got, path="", problem="", place="", folder="", text="t")
    assert out["title"] == "규칙 점검: 공통" and out["repo"] == _cc(world) and out["path"] == "~/.claude"


def test_marks_reads_only_from_rules_fix_markers():
    conn = tracker.connect()
    try:
        m = rules_fix.marker("fix", "~/git/aa/CLAUDE.md", "over")
        a = tracker.create(conn, "열림", body=m, tags="repo:aa,from:rules", size="S")
        b = tracker.create(conn, "닫힘", body=m, tags="from:rules", state="done", size="S")
        tracker.create(conn, "표지 없음", body="그냥", tags="from:rules", size="S")
        tracker.create(conn, "태그 없음", body=m, tags="repo:aa", size="S")
        tracker.create(conn, "추가", body=rules_fix.marker("add", "~/x", ""), tags="from:rules", size="S")
        got = rules_fix.marks(conn)
    finally:
        conn.close()
    assert got == {"open": {("~/git/aa/CLAUDE.md", "over"): a}, "done": {("~/git/aa/CLAUDE.md", "over"): [b]}}
    assert rules_fix.marks_safe() == got


# ── POST /rules/fix ───────────────────────────────────────────────────

import json

import config
import console
import issues
import newissue
from helpers import LiveConsole

TOKEN = "rules-fix-token"


def _fake_launch(monkeypatch):
    seen = []

    def fake(conn, iid, *, back="/issues", mode=None):
        seen.append((iid, mode))
        return issues.NewLaunch(True, f"/issues/{iid}/talk", "", "")
    monkeypatch.setattr(issues, "launch_new", fake)
    monkeypatch.setattr(newissue, "_repo_tags", lambda conn, key, *, launches: repos.swap_tag("", key))
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    return seen


def _post(c, token=TOKEN, **fields):
    st, _loc, body = c.post("/rules/fix", fields, token=token)
    return st, json.loads(body)


def test_post_fix_makes_issue_in_owner_repo_and_launches(world, monkeypatch):
    seen = _fake_launch(monkeypatch)
    got = rules.measure("bb", lim=LIM)
    over = next(p for p in got["repo"]["problems"] if p["kind"] == "over")
    with LiveConsole() as c:
        st, obj = _post(c, kind="fix", repo="bb", path=over["fixpath"], problem="over", text="나눠라")
    assert st == 200 and obj["ok"] and obj["repo"] == "bb" and obj["launched"] and not obj["queued"]
    assert obj["loc"].startswith(f"/issues/{obj['issue']}") and obj["repo_name"] == "비비"
    conn = tracker.connect()
    try:
        row = tracker.get(conn, obj["issue"])
    finally:
        conn.close()
    assert row["title"].startswith("규칙 고치기: ")
    assert ",from:rules," in f",{row['tags']}," and ",repo:bb," in f",{row['tags']},"
    assert rules_fix.parse_marker(row["body"]) == ("fix", over["fixpath"], "over")
    assert seen == [(obj["issue"], None)]


def test_post_says_it_waits_for_a_slot(world, monkeypatch):
    """`queued` 는 설정이 안 띄운 것이고 `waiting` 은 API 자리를 기다리는 것이다(이슈 #20731)."""
    _fake_launch(monkeypatch)
    monkeypatch.setattr(issues, "launch_new", lambda conn, iid, **k: issues.NewLaunch(False, "/x", issues.QUEUED_TEXT, waiting=True))
    with LiveConsole() as c:
        st, obj = _post(c, kind="audit", repo="aa", text="점검")
    assert st == 200 and (obj["launched"], obj["queued"], obj["waiting"], obj["why"]) == (False, False, True, issues.QUEUED_TEXT)


def test_post_audit_launches_probe_and_queue_setting_skips_launch(world, monkeypatch):
    seen = _fake_launch(monkeypatch)
    with LiveConsole() as c:
        st, obj = _post(c, kind="audit", repo="aa", text="점검")
        assert st == 200 and seen[-1][1] == "probe"
        conn = tracker.connect()
        try:
            tracker.setting_set(conn, "rules.fix_launch", "queue")
        finally:
            conn.close()
        st, obj = _post(c, kind="add", repo="aa", place="auto", text="새 규칙 글")
    assert st == 200 and obj["queued"] and not obj["launched"] and len(seen) == 1


def test_post_refusals(world, monkeypatch):
    _fake_launch(monkeypatch)
    with LiveConsole() as c:
        assert _post(c, kind="fix", repo="bb", path="~/x", problem="", text="  ")[0] == 400       # 빈 글
        assert _post(c, kind="zap", repo="bb", text="t")[0] == 400
        assert _post(c, kind="add", repo="zz-unknown", place="auto", text="t")[0] == 400
        assert _post(c, kind="fix", repo="bb", path="~/nope.md", problem="", text="t")[0] == 404
        assert _post(c, token="wrong", kind="add", repo="bb", place="auto", text="t")[0] == 403
    conn = tracker.connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM issue WHERE (','||tags||',') LIKE '%,from:rules,%'").fetchone()[0] == 0
    finally:
        conn.close()


def test_post_pick_refused_creates_nothing(world, monkeypatch):
    _fake_launch(monkeypatch)

    def refuse(conn, key, *, launches):
        raise repos.PickRefused(409, key, key, repos.UNKNOWN)
    monkeypatch.setattr(newissue, "_repo_tags", refuse)
    with LiveConsole() as c:
        st, obj = _post(c, kind="audit", repo="aa", text="점검")
    assert st == 409 and not obj["ok"]
    conn = tracker.connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM issue WHERE (','||tags||',') LIKE '%,from:rules,%'").fetchone()[0] == 0
    finally:
        conn.close()


def test_removed_repo_in_cached_result_is_404_not_500(world, monkeypatch):
    """캐시 결과가 그새 등록에서 빠진 저장소를 가리키면(범위 확인 뒤 등록이 바뀐 틈) 500 이 아니라 「다시 읽기」 404 다."""
    got = rules.measure("bb", lim=LIM)
    _refused(lambda: rules_fix._root("zz-gone"), 404)
    real, calls = rules.registry, []

    def registry():
        calls.append(1)
        out = real()
        if len(calls) > 1:                      # 첫 부름(범위 확인)만 보이고 그 뒤는 빠진 등록
            out.pop("bb")
        return out
    monkeypatch.setattr(rules, "registry", registry)
    monkeypatch.setattr(rules, "cached", lambda key, **k: (got, None, None, False))
    code, obj = rules_fix.handle_post({"kind": ["audit"], "repo": ["bb"], "text": ["점검"]})
    assert code == 404 and "다시 읽기" in obj["error"]


def test_fix_title_and_audit_target_are_what_plan_uses(world):
    """화면 귀띔(작업 8)과 서버 제목이 한 함수에서 나온다 — 고치기·점검 둘 다."""
    got = rules.measure("bb", lim=LIM)
    over = next(p for p in got["repo"]["problems"] if p["kind"] == "over")
    part, p, row = rules_fix.find(got, over["fixpath"], "over")
    out = rules_fix.plan("fix", got, path=over["fixpath"], problem="over", place="", folder="", text="줄여라")
    assert rules_fix.fix_title(p, row, over["fixpath"]) == out["title"]
    top = next(L for L in got["repo"]["layers"] if L["id"] == "repo")["rows"][0]
    assert rules_fix.fix_title(None, top, top["path"]) == "규칙 고치기: project-configs/bb/CLAUDE.md"
    audit = rules_fix.plan("audit", got, path="", problem="", place="", folder="", text="봐라")
    assert rules_fix.audit_target(got) == (audit["repo"], audit["title"])
    common = rules.measure("", lim=LIM)
    assert rules_fix.audit_target(common) == (_cc(world), "규칙 점검: 공통")


def test_fix_body_lists_every_same_kind_problem_of_the_file():
    """표지 짝이 (경로, 종류)라 이슈 하나가 그 파일의 같은 종류 문제를 다 맡는다 — 본문 사실 줄도 둘 다(제목은 그대로)."""
    path = "~/git/aa/docs/d.md"
    row = {"path": path, "kind": "linked", "owner": "aa", "rel": "docs/d.md", "src": None}

    def link(line, target):
        return {"id": f"link:{path}:{line}", "kind": "link", "st": "fix", "title": "규칙의 링크가 없는 파일을 가리킨다",
                "sub": f"{line}행 · {target}", "path": path, "fixpath": path, "line": line, "target": target}
    other = dict(link(5, "../o.md"), fixpath="~/git/aa/o.md", path="~/git/aa/o.md", id="link:o")
    part = {"key": "aa", "name": "에이", "layers": [{"id": "linked", "rows": [row]}],
            "problems": [link(79, "../x/minors.md"), other, link(709, "../../hr/CLAUDE.md")]}
    got = {"scope": "aa", "common": None, "repo": part}
    out = rules_fix.plan("fix", got, path=path, problem="link", place="", folder="", text="고쳐라")
    assert "79행 · ../x/minors.md · 대상 ../x/minors.md" in out["body"]
    assert "709행 · ../../hr/CLAUDE.md · 대상 ../../hr/CLAUDE.md" in out["body"]
    assert "../o.md" not in out["body"]                                    # 다른 파일의 같은 종류는 안 든다
    assert out["title"] == "규칙 고치기: docs/d.md 끊긴 링크" and out["body"].count("- 문제:") == 2
