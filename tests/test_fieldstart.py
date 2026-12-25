"""기술지원 시작(이슈 #2022) — `fieldstart` 의 제목·입력 검사·본문 채우기·저장소 고르기·발사·살려 둠과 세 길(API·화면·CLI).

발사는 사람 발사 알맹이(`issues._launch_core`)를 가짜로 바꾼다 — 진짜 세션은 띄우지 않는다. 라우트 시험의 발사는
루트 conftest 의 `dispatch.run_claude` 스텁이 받는다(`backgrounded · deadbeef`). 팀 시험만 진짜 `dispatch.run_claude` 를 지나
담당 문턱까지 재고 그 안의 `work.run` 을 막는다.
"""
import datetime
import json
import os
import re
import subprocess
import sys

import pytest

import config
import console
import dispatch
import fieldstart
import helpers
import issues
import repos
import screensend
import sessguard
import sitecfg
import team_fixture
import tracker
import work
from helpers import LiveConsole

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAY = datetime.date(2026, 11, 24)


def _label(conn, key, name):
    repos.store_probe(conn, "local", key, {"sha": "abc1234", "error": "", "trusted": True, "text":
                      f'schema = 1\n[repo]\nlabel = "{name}"\nbase = "main"\n[gate]\ncmd = ["bin/t"]\n'})


@pytest.fixture(autouse=True)
def folders(tmp_path, monkeypatch):
    """저장소 셋 — `aa`(이름 「Alpha」, 전체 기본), `bb`(「관제소」), `nt`(「새것」, 폴더 신뢰 없음). 발사 자리 판정은 진짜다.
    사이트 설정 `[field] tags` 는 `repo:aa` 다 — 저장소를 안 고른 시작은 이 꼬리표로만 간다(이슈 #20179, 고치는 것은 `site_tags`)."""
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "aa")
    (tmp_path / "site.toml").write_text('[field]\ntags = "repo:aa"\n', encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(tmp_path / "site.toml"))
    sitecfg.reset_for_tests()
    monkeypatch.setattr(repos, "launch_cwd", helpers._REAL_LAUNCH_CWD)
    monkeypatch.setenv("HOME", str(tmp_path))
    c = tracker.connect()
    for key, name in (("aa", "Alpha"), ("bb", "관제소"), ("nt", "새것")):
        (tmp_path / key).mkdir()
        repos.add(c, key, github=f"own/{key}", base="main")
        repos.bind(c, key, "local", str(tmp_path / key))
        _label(c, key, name)
    c.close()
    (tmp_path / ".claude.json").write_text(json.dumps({"projects": {
        str(tmp_path / k): {"hasTrustDialogAccepted": True} for k in ("aa", "bb")}}), encoding="utf-8")
    return tmp_path


def _ok_launch(calls, bg="abcd1234"):
    """`_launch_core` 대역 — 받은 인자를 적고 세션 행을 실제로 남긴다(살려 둠이 그 행을 켠다)."""
    def launch(conn, iid, row, opts, prompt):
        calls.append((iid, dict(opts), prompt))
        tracker.add_session(conn, iid, "t", "", bg, auto_next=0, ctx_max=opts["ctx_max"],
                            model=opts["model"], effort=opts["effort"], skip_perms=1, perm_mode="", notify=1)
        return issues.LaunchResult("ok", bg=bg)
    return launch


def _free(conn, iid):
    return sessguard.Verdict(True)


def _live(bg="abcd1234", cwd=""):
    """산 세션 하나가 있다는 가드."""
    row = {"bg": bg, "sid": bg, "status": "idle", "busy": False, "cwd": cwd}
    return lambda conn, iid: sessguard.Verdict(False, "이 이슈에 산 세션이 있다", live=(row,))


# ── 순수 부품 ───────────────────────────────────────────────────────────


def test_title_and_input_checks():
    assert fieldstart.title_for("한빛", "2026-11-24") == "[기술지원] 2026-11-24 한빛"
    assert fieldstart.clean_site("  한빛 은행 ") == "한빛 은행"
    for bad in ("", "   ", "가" * 41, "a\nb", "a\tb", "x{wd_bin}"):
        with pytest.raises(fieldstart.Refused):
            fieldstart.clean_site(bad)
    assert fieldstart.clean_site("가" * 40) == "가" * 40
    assert fieldstart.clean_date("", today=DAY) == "2026-11-24"
    assert fieldstart.clean_date("2026-02-28") == "2026-02-28"
    for bad in ("2026-02-30", "26-11-24", "2026/11/24", "2026-11-24x"):
        with pytest.raises(fieldstart.Refused):
            fieldstart.clean_date(bad)


def test_the_guide_tells_a_sent_screen_from_a_site_symptom():
    body = fieldstart.render_body("어느 사이트", "2026-12-08", 7)
    part = body.split(f"### `{screensend.HEAD}`", 1)[1].split("\n### ", 1)[0]
    assert "관제소 자체의 개선 요청" in part and "watchdog capture shot --url" in part and "issue-log 7 " in part
    assert "{{" not in body


def test_render_body_fills_placeholders_site_last():
    body = fieldstart.render_body("{{date}}사이트", "2026-11-24", 77)
    assert "{{issue}}" not in body and "{{date}}" not in body.replace("{{date}}사이트", "")
    assert "오늘 사이트는 {{date}}사이트 다" in body                  # 사이트 속 자리표시는 다시 안 채운다
    assert "watchdog issue-log 77 " in body and "#77 2026-11-24" in body
    assert "keep-session" not in body and "이번 판 합격선" not in body and "발사 방법" not in body
    assert "살려 둠은 관제소가 켜 두었다" in body


def test_template_has_no_location_literal_or_single_braces():
    with open(fieldstart.TEMPLATE, encoding="utf-8") as f:
        text = f.read()
    assert "<이 이슈 번호>" not in text
    stripped = (text.replace("{{issue}}", "").replace("{{site}}", "").replace("{{date}}", "")
                .replace("{{quick}}", ""))
    assert "{" not in stripped and "}" not in stripped
    assert "tools/watchdog" not in text and "curl" not in text


def test_template_tells_to_pass_src_mid():
    """짝 기록(이슈 #20161 판 2) — 사람 글 때문에 한 일에 그 글의 대화 번호를 붙이라는 한 줄."""
    body = fieldstart.render_body("사이트", "2026-01-01", 7)
    assert "--src-mid <대화 번호>" in body
    assert "issue-log <새 번호> --src-mid <둘째 글>" in body


def test_quick_commands_only_for_field_issues(conn):
    """빠른 명령(이슈 #2395) — 기술지원 태그가 있는 이슈만 `QUICK` 차례 그대로, 아니면 빈 목록."""
    field = tracker.get(conn, tracker.create(conn, "[기술지원] 2026-11-24 한빛", tags="기술지원,repo:x", size="S"))
    other = tracker.get(conn, tracker.create(conn, "보통 이슈", tags="기술지원팀", size="S"))
    got = fieldstart.quick_commands(field)
    assert [q["cmd"] for q in got] == ["마무리", "고쳐", "패치", "답장", "메모"]
    assert got[0] == {"cmd": "마무리", "desc": "현장 마무리 이슈 띄우기", "text": "마무리"}
    assert got[-1]["text"] == "이걸 [현장 메모]로 남겨 줘: "
    assert fieldstart.quick_commands(other) == [] and fieldstart.quick_commands(None) == []
    assert fieldstart.quick_commands({"tags": None}) == []


def test_quick_commands_match_the_prompt():
    """지침의 「빠른 명령」 절은 `QUICK` 에서 채우고, 「마무리」 트리거·「고쳐 줘」「패치 만들어 줘」 요청 글이 지침과 같다."""
    body = fieldstart.render_body("한빛", "2026-11-24", 77)
    assert "{{quick}}" not in body
    for _cmd, desc, text in fieldstart.QUICK:
        assert f"- 「{text.strip()}」 — {desc}" in body
    assert "사람이 「마무리」라고 하면" in body
    assert "「고쳐 줘」「패치 만들어 줘」" in body
    texts = {t for _c, _d, t in fieldstart.QUICK}
    assert {"마무리", "고쳐 줘", "패치 만들어 줘"} <= texts


def test_recent_sites_newest_first_unique(conn):
    for t in ("[기술지원] 2026-11-20 가", "[기술지원] 2026-11-21 나", "[기술지원] 2026-11-22 가", "다른 이슈"):
        tracker.create(conn, t, size="S")
    assert fieldstart.recent_sites(conn) == ["가", "나"]


def test_extra_tags_from_site(tmp_path, monkeypatch):
    p = tmp_path / "site.toml"
    p.write_text('[field]\ntags = "repo:x"\n', encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()
    assert fieldstart.extra_tags() == "repo:x"


# ── start ───────────────────────────────────────────────────────────────


def test_start_creates_issue_launches_probe_and_keeps(conn):
    calls = []
    got = fieldstart.start(conn, "한빛", "2026-11-24", launch=_ok_launch(calls), guard=_free)
    assert got["launched"] and got["created"] and not got["existing"] and got["kept"] and got["bg"] == "abcd1234"
    row = tracker.get(conn, got["issue"])
    assert row["title"] == "[기술지원] 2026-11-24 한빛" and row["owner"] == "me" and row["size"] == "S"
    assert row["tags"].split(",")[0] == "기술지원"
    assert (row["launch_model"], row["launch_effort"]) == ("opus", "high")
    assert f"watchdog issue-log {got['issue']} " in row["body"] and "오늘 사이트는 한빛 다" in row["body"]
    (iid, opts, prompt), = calls
    assert iid == got["issue"]
    assert opts == {"model": "opus", "effort": "high", "ctx_max": 90, "notify": 1, "skip_perms": 1,
                    "perm_mode": "", "mode": "probe"}
    assert prompt.startswith(f'관제소 이슈 #{iid} 「{row["title"]}」 조사.\n')   # 조사만 방향의 발사문
    assert "오늘 사이트는 한빛 다" in prompt and "issue-close 를 부르지 마라" in prompt
    keep = conn.execute("SELECT keep FROM issue_session WHERE issue_id=? AND bg_id=?",
                        (iid, "abcd1234")).fetchone()[0]
    assert keep == 1
    logs = [r[0] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=?", (iid,))]
    assert "[기술지원 시작] 세션 abcd1234 — 살려 둠 켬" in logs


def test_start_with_live_session_does_not_launch(conn):
    first = fieldstart.start(conn, "한빛", "2026-11-24", launch=_ok_launch([]), guard=_free)
    calls = []
    got = fieldstart.start(conn, "한빛", "2026-11-24", launch=_ok_launch(calls),
                           guard=_live())
    assert calls == [] and got["existing"] and not got["launched"] and got["bg"] == "abcd1234"
    assert got["issue"] == first["issue"] and not got["created"]


def test_start_concurrent_calls_launch_once(conn):
    """발사 중 두 번째 누름(머지 전 리뷰 Important) — 세션 행은 발사가 돌아온 뒤에 기록되니, 잠금이 없으면 두
    번째 요청이 가드를 지나 같은 이슈에 세션이 둘 뜬다. 잠금이 있으면 두 번째는 산 세션을 보고 `existing` 이다."""
    import threading
    import time
    calls, results = [], []
    inner = _ok_launch(calls)

    def slow_launch(c, iid, row, opts, prompt):
        time.sleep(0.3)
        return inner(c, iid, row, opts, prompt)

    def guard(c, iid):
        live = c.execute("SELECT bg_id FROM issue_session WHERE issue_id=?", (iid,)).fetchone()
        return _live(live[0])(c, iid) if live else _free(c, iid)

    def one():
        c = tracker.connect()
        try:
            results.append(fieldstart.start(c, "한빛", "2026-11-24", launch=slow_launch, guard=guard))
        finally:
            c.close()

    ts = [threading.Thread(target=one) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(10)
    assert len(calls) == 1
    assert sorted((r["launched"], r["existing"]) for r in results) == [(False, True), (True, False)]
    assert len({r["issue"] for r in results}) == 1


def test_start_existing_rekeeps_live_session(conn):
    first = fieldstart.start(conn, "한빛", "2026-11-24", launch=_ok_launch([]), guard=_free)
    conn.execute("UPDATE issue_session SET keep=0 WHERE issue_id=?", (first["issue"],))
    conn.commit()
    got = fieldstart.start(conn, "한빛", "2026-11-24", launch=_ok_launch([]),
                           guard=_live())
    assert got["existing"] and got["kept"]
    assert conn.execute("SELECT keep FROM issue_session WHERE issue_id=?", (first["issue"],)).fetchone()[0] == 1


def test_site_inner_spaces_collapse():
    assert fieldstart.clean_site("  한빛   은행 ") == "한빛 은행"


def test_start_reuses_open_issue_without_live_session(conn):
    first = fieldstart.start(conn, "한빛", "2026-11-24", launch=_ok_launch([]), guard=_free)
    calls = []
    got = fieldstart.start(conn, "한빛", "2026-11-24", launch=_ok_launch(calls, bg="beef0001"), guard=_free)
    assert got["issue"] == first["issue"] and not got["created"] and got["launched"] and calls
    n = conn.execute("SELECT COUNT(*) FROM issue WHERE title=?", ("[기술지원] 2026-11-24 한빛",)).fetchone()[0]
    assert n == 1


def test_start_ignores_done_and_untagged_same_title(conn):
    done = tracker.create(conn, "[기술지원] 2026-11-24 한빛", size="S", tags="기술지원")
    tracker.update(conn, done, state="done")
    tracker.create(conn, "[기술지원] 2026-11-24 한빛", size="S", tags="다른")
    got = fieldstart.start(conn, "한빛", "2026-11-24", launch=_ok_launch([]), guard=_free)
    assert got["created"] and got["issue"] not in (done,)


def test_start_launch_failure_keeps_issue_and_logs(conn):
    def fail(conn, iid, row, opts, prompt):
        return issues.LaunchResult("fail", code=502, reason="띄우지 못했다(rc=1) — 끊김")
    got = fieldstart.start(conn, "한빛", "2026-11-24", launch=fail, guard=_free)
    assert got["failed"] and not got["launched"] and got["issue"]
    assert tracker.get(conn, got["issue"]) is not None
    texts = [r[0] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=?", (got["issue"],))]
    assert any(t.startswith(issues.LAUNCH_FAIL_HEAD) for t in texts)
    again = fieldstart.start(conn, "한빛", "2026-11-24", launch=_ok_launch([]), guard=_free)
    assert again["issue"] == got["issue"] and again["launched"]


def test_start_registry_failure_creates_nothing(conn, tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", os.path.join(__file__, "registry"))  # 폴더 아님 = 못 읽음(없음은 빈 목록, #20089)
    with pytest.raises(fieldstart.Refused) as e:
        fieldstart.start(conn, "한빛", "2026-11-24", launch=_ok_launch([]))
    assert e.value.code == 409 and str(e.value).startswith("세션 레지스트리를 못 읽었다")
    assert str(e.value).endswith("아무것도 만들지 않았다") and _count(conn) == 0


def test_start_bad_input_creates_nothing(conn):
    with pytest.raises(fieldstart.Refused):
        fieldstart.start(conn, "", "2026-11-24", launch=_ok_launch([]), guard=_free)
    assert _count(conn) == 0


def test_default_guard_reads_sessguard(conn):
    """기본 가드는 산 세션 가드(`sessguard.check_start`) 그대로 — 빈 등록부면 띄워도 된다."""
    iid = tracker.create(conn, "x", size="S")
    assert fieldstart._guard(conn, iid).ok and fieldstart._guard(conn, None).ok


def test_keep_session_helper(conn):
    iid = tracker.create(conn, "x", size="S")
    assert issues._keep_session(conn, iid, "nope0000") == (False, [])
    tracker.add_session(conn, iid, "t", "", "abcd1234")
    assert issues._keep_session(conn, iid, "abcd1234") == (True, [])


# ── 저장소(이슈 #20028 결정 68~75) ────────────────────────────────────────

TITLE = "[기술지원] 2026-11-24 한빛"


def _count(conn):
    return conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]


def _issue(conn, tags):
    return tracker.create(conn, TITLE, tags=f"기술지원,{tags}", owner="me", size="S")


def _tags(conn, iid):
    return tracker.get(conn, iid)["tags"]


def _picks(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith("[저장소]")]


def _start(conn, repo="", *, guard=_free, launch=None, **kw):
    return fieldstart.start(conn, "한빛", "2026-11-24", repo=repo, guard=guard, launch=launch or _ok_launch([]), **kw)


@pytest.fixture
def site_tags(tmp_path, monkeypatch):
    """사이트 설정 `[field] tags` 를 정하는 함수."""
    def put(tags):
        (tmp_path / "site.toml").write_text(f'[field]\ntags = "{tags}"\n', encoding="utf-8")
        monkeypatch.setenv("WATCHDOG_SITE", str(tmp_path / "site.toml"))
        sitecfg.reset_for_tests()
    return put


def test_새_이슈는_고른_저장소로_만들고_거기서_띄운다(conn, folders, site_tags, monkeypatch):
    site_tags("repo:aa,현장")
    cwds = []

    def run(*a, cwd="", **kw):
        cwds.append(cwd)
        return "n", 0, "backgrounded · deadbeef · x"
    monkeypatch.setattr(dispatch, "run_claude", run)
    got = fieldstart.start(conn, "한빛", "2026-11-24", repo="bb")
    assert _tags(conn, got["issue"]) == "기술지원,repo:bb,현장" and _picks(conn, got["issue"]) == []
    assert got["launched"] and cwds == [str(folders / "bb")]
    assert (got["repo"], got["repo_name"], got["repo_at"], got["repo_note"], got["prev"]) == (
        "bb", "관제소", "관제소에서", "고른 값", None)


@pytest.mark.parametrize("key,code,said", [
    ("ghost", 400, "모르는 저장소다: ghost — 아무것도 만들지 않았다"),
    ("nt", 409, "새것에서 세션을 못 띄운다 — 폴더 신뢰가 없다. 아무것도 만들지 않았다")])
def test_모르는_키와_못_띄우는_저장소는_만들기_전에_거절한다(conn, site_tags, key, code, said):
    with pytest.raises(fieldstart.Refused) as e:
        _start(conn, key)
    assert (e.value.code, str(e.value)) == (code, said) and _count(conn) == 0
    site_tags(f"repo:{key}")                                                # 설정 기본값도 같은 문을 지난다
    with pytest.raises(fieldstart.Refused) as e:
        _start(conn)
    assert (e.value.code, str(e.value)) == (code, said) and _count(conn) == 0


NO_FIELD_TAG = "기술지원 창의 저장소 꼬리표가 없다 — site.toml [field] tags 에 repo:<키> 를 둔다"


@pytest.mark.parametrize("default", ["aa", ""])
def test_설정에_저장소_꼬리표가_없으면_만들지_않는다(conn, monkeypatch, site_tags, default):
    """저장소를 안 고르고 설정에도 `repo:` 가 없으면 사이트 기본 저장소로 떨어지지 않고 거절한다(이슈 #20179) — 기본이 있어도."""
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", default)
    site_tags("현장")
    with pytest.raises(fieldstart.Refused) as e:
        _start(conn)
    assert (e.value.code, str(e.value)) == (409, NO_FIELD_TAG) and _count(conn) == 0


def test_있는_이슈에_못_띄우는_저장소면_바꾸지_않는다(conn):
    iid = _issue(conn, "repo:aa")
    with pytest.raises(fieldstart.Refused) as e:
        _start(conn, "nt", guard=_live())
    assert str(e.value).endswith("폴더 신뢰가 없다. 아무것도 바꾸지 않았다") and _tags(conn, iid) == "기술지원,repo:aa"


@pytest.mark.parametrize("was,prev,name,note", [
    ("repo:aa", "aa", "Alpha", "Alpha 에서 바꿈"), ("x", "", "안 정함", "고른 값"),     # 꼬리표 없으면 「안 정함」(이슈 #20179 판 2)
    ("repo:nt", "nt", "새것", "새것에서 바꿈"), ("repo:ghost", "ghost", "ghost", "ghost 에서 바꿈")])
def test_산_세션이_없으면_바꾸고_거기서_띄운다(conn, was, prev, name, note):
    iid, calls = _issue(conn, was), []
    got = _start(conn, "bb", launch=_ok_launch(calls))
    assert (got["issue"], got["launched"], got["prev"], got["repo_name"], got["repo_note"]) == (iid, True, prev, "관제소", note)
    assert len(calls) == 1 and repos.issue_tag_repo(conn, iid) == "bb"
    assert _picks(conn, iid) == [f"[저장소] {name} → 관제소 — 기술지원 시작에서 골랐다"]


def test_머지_요청이_줄에_선_이슈는_저장소를_안_바꾸고_안_띄운다(conn):
    """다시 고르기의 서버 규칙(이슈 #20179 판 2 작업 3)이 기술지원 시작에도 걸린다."""
    iid, calls = _issue(conn, "repo:aa"), []
    conn.execute("INSERT INTO merge_request(issue_id, repo, branch, state, created, updated) VALUES(?,'aa','wt','waiting','t','t')",
                 (iid,))
    conn.commit()
    with pytest.raises(fieldstart.Refused) as e:
        _start(conn, "bb", launch=_ok_launch(calls))
    assert (e.value.code, str(e.value)) == (409, "머지 요청이 줄에 서 있다 — 머지되거나 빠진 뒤 바꾼다. 아무것도 바꾸지 않았다")
    assert calls == [] and _tags(conn, iid) == "기술지원,repo:aa" and _picks(conn, iid) == []


def test_풀리는_저장소가_같으면_조용히_붙인다(conn):
    iid = _issue(conn, "x")
    tracker.project_create(conn, "pj", "프로젝트")                                 # 프로젝트 기본으로 aa 에 풀린다
    repos.set_default(conn, "pj", "aa")
    assert tracker.set_issue_projects(conn, iid, [tracker.project_get(conn, "pj")["id"]])
    got = _start(conn, "aa")
    assert (got["prev"], got["repo_note"], got["launched"]) == (None, "고른 값", True)
    assert _tags(conn, iid) == "기술지원,x,repo:aa"


def test_산_세션이_있으면_저장소만_바꾸고_안_띄운다(conn, folders):
    iid, calls = _issue(conn, "repo:aa"), []
    tracker.add_session(conn, iid, "t", "", "abcd1234")
    got = _start(conn, "bb", guard=_live(cwd=str(folders / "aa" / "wt")), launch=_ok_launch(calls))
    assert calls == [] and got["existing"] and got["kept"] and not got["launched"]
    assert (got["prev"], got["live_at"], got["repo_name"]) == ("aa", "Alpha 에서", "관제소")
    assert repos.issue_tag_repo(conn, iid) == "bb"
    got = _start(conn, "bb", guard=_live(), launch=_ok_launch(calls))       # 같은 값 — 바꿀 것이 없다. 폴더는 못 읽었다
    assert calls == [] and got["existing"] and (got["prev"], got["live_at"]) == (None, "")
    assert len(_picks(conn, iid)) == 1


def test_열기로_그린_제출은_그새_세션이_끝났어도_안_띄운다(conn):
    iid, calls = _issue(conn, "repo:aa"), []
    got = _start(conn, "bb", launch=_ok_launch(calls), open_only=True)
    assert calls == [] and (got["issue"], got["prev"], got["launched"], got["existing"]) == (iid, "aa", False, False)
    assert repos.issue_tag_repo(conn, iid) == "bb"
    tracker.update(conn, iid, state="done")                                 # 이슈까지 닫혔으면 새로 만들지도 않는다
    with pytest.raises(fieldstart.Refused) as e:
        _start(conn, "bb", launch=_ok_launch(calls), open_only=True)
    assert e.value.code == 409 and calls == [] and _count(conn) == 1


@pytest.mark.parametrize("open_only", [False, True])
def test_산_세션_없는_거절은_저장소도_안_바꾼다(conn, open_only):
    iid = _issue(conn, "repo:aa")
    got = _start(conn, "bb", guard=lambda c, i: sessguard.Verdict(False, "인계 중"), open_only=open_only)
    assert got["refused"] and got["reason"] == "인계 중" and got["prev"] is None
    assert _tags(conn, iid) == "기술지원,repo:aa" and _picks(conn, iid) == []


def test_저장소를_안_주면_있는_이슈의_값을_둔다(conn, site_tags):
    site_tags("repo:bb")
    iid = _issue(conn, "repo:aa")
    got = _start(conn)
    assert (got["repo"], got["repo_note"], got["prev"]) == ("aa", "이슈에 정해진 값", None) and _tags(conn, iid) == "기술지원,repo:aa"
    tracker.update(conn, iid, state="done")
    got = _start(conn)
    assert (got["repo"], got["repo_note"]) == ("bb", "설정 기본값") and _tags(conn, got["issue"]) == "기술지원,repo:bb"


def test_바꿨는데_못_띄우면_바꾼_값을_둔다(conn):
    iid = _issue(conn, "repo:aa")

    def fail(conn, iid, row, opts, prompt):
        return issues.LaunchResult("fail", code=502, reason="띄우지 못했다(rc=1) — 끊김")
    got = _start(conn, "bb", launch=fail)
    assert got["failed"] and got["prev"] == "aa" and repos.issue_tag_repo(conn, iid) == "bb"


# ── API·화면 ─────────────────────────────────────────────────────────────


def test_parse_body_form_and_json():
    assert fieldstart.parse_body(b"site=%ED%95%9C&date=2026-11-24&repo=bb") == ("한", "2026-11-24", "bb")
    assert fieldstart.parse_body('{"site": "한"}'.encode(), "application/json") == ("한", "", "")
    with pytest.raises(fieldstart.Refused):
        fieldstart.parse_body(b"{x", "application/json")


@pytest.fixture
def tok(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")


def test_api_route_launches_and_keeps(tok):
    with LiveConsole() as c:
        code, _h, raw = c.request("POST", fieldstart.API_PATH,
                                  {"X-Watchdog-Token": "tok", "Content-Type": "application/x-www-form-urlencoded"},
                                  "site=%ED%95%9C%EB%B9%9B&date=2026-11-24".encode())
        obj = json.loads(raw)
        assert code == 200, raw
        assert obj["ok"] and obj["launched"] and obj["kept"] and obj["bg"] == "deadbeef"
        assert obj["url"].endswith(f"/issues/{obj['issue']}")
        code2, _h, raw2 = c.request("POST", fieldstart.API_PATH,
                                    {"X-Watchdog-Token": "tok", "Content-Type": "application/json"},
                                    json.dumps({"site": "", "date": ""}).encode())
        assert code2 == 400 and json.loads(raw2)["error"]
        code3, _h, _raw3 = c.request("POST", fieldstart.API_PATH, {"X-Watchdog-Token": "bad"}, b"site=x")
        assert code3 == 403


def test_api_route_refuses_on_guard(tok, monkeypatch):
    conn = tracker.connect()
    tracker.create(conn, "[기술지원] 2026-11-24 x", tags="기술지원", size="S")
    conn.close()
    monkeypatch.setattr(fieldstart, "_guard", lambda conn, iid: sessguard.Verdict(False, "인계 중"))
    with LiveConsole() as c:
        code, _h, raw = c.request("POST", fieldstart.API_PATH,
                                  {"X-Watchdog-Token": "tok", "Content-Type": "application/x-www-form-urlencoded"},
                                  b"site=x&date=2026-11-24")
    obj = json.loads(raw)
    assert code == 409 and obj["issue"] and obj["error"] == "인계 중"


def test_API_는_저장소를_받고_어느_저장소에서_왜_떴는지_답한다(tok):
    def call(c, **kw):
        code, _h, raw = c.request("POST", fieldstart.API_PATH, {"X-Watchdog-Token": "tok", "Content-Type": "application/json"},
                                  json.dumps({"site": "한빛", "date": "2026-11-24", **kw}).encode())
        return code, json.loads(raw)
    with LiveConsole() as c:
        assert call(c, repo="ghost") == (400, {"ok": False, "error": "모르는 저장소다: ghost — 아무것도 만들지 않았다"})
        assert call(c, repo="nt")[0] == 409
        code, obj = call(c, repo="bb")
    assert code == 200 and {k: obj[k] for k in ("repo", "repo_name", "repo_at", "repo_note", "live_at", "repoed")} == {
        "repo": "bb", "repo_name": "관제소", "repo_at": "관제소에서", "repo_note": "고른 값", "live_at": "", "repoed": False}


def test_page_and_form_route(tok):
    conn = tracker.connect()
    tracker.create(conn, "[기술지원] 2026-11-20 한빛", size="S", tags="기술지원")
    conn.close()
    with LiveConsole() as c:
        code, page = c.get(fieldstart.PATH)
        assert code == 200 and 'action="/field/start"' in page and '<option value="한빛">' in page
        assert 'type="date"' in page
        code, loc, _b = c.post(fieldstart.START_PATH, {"site": "새사이트", "date": "2026-11-24", "repo": "bb"}, token="tok")
        assert code == 302 and re.fullmatch(r"/issues/[0-9]+", loc), (code, loc)
        code, _loc, body = c.post(fieldstart.START_PATH, {"site": "", "date": "", "repo": "bb"}, token="tok")
        assert code == 400 and "띄우지 못했다" in body
        code, _loc, body = c.post(fieldstart.START_PATH, {"site": "다른곳"}, token="tok")
        assert code == 400 and "어느 저장소 일인지 고른다" in body
        code, _loc, _b = c.post(fieldstart.START_PATH, {"site": "x"}, token="bad")
        assert code == 403


def _data(page):
    return json.loads(re.search(r"<script[^>]* data-fd-data>(.*?)</script>", page, flags=re.S).group(1))


def test_화면은_저장소를_미리_고르지_않고_못_띄우는_것은_잠근다(conn):
    page = fieldstart.render_page("t", today=DAY)
    radios = re.findall(r'<input type="radio" name="repo"[^>]*>', page)
    assert len(radios) == 3 and not any(" checked" in x for x in radios) and [" disabled" in x for x in radios] == [False, False, True]
    assert 'value="2026-11-24"' in page and "안 고름" not in page
    assert _data(page) == {"repos": {"aa": {"at": "Alpha에서 시작", "to": "Alpha 로"}, "bb": {"at": "관제소에서 시작", "to": "관제소로"}},
                           "issues": {}}


def test_쪽에는_열린_기술지원_이슈만_싣고_새것이_이긴다(conn):
    old, new = _issue(conn, "repo:aa"), _issue(conn, "repo:bb")
    for title, tags, state in (("[기술지원] 2026-11-25 끝", "기술지원", "done"), ("[기술지원] 2026-11-25 남", "다른", "open"),
                               ("[기술지원] 날짜없음", "기술지원", "open"), ("보통 이슈", "기술지원", "open")):
        tracker.update(conn, tracker.create(conn, title, tags=tags, size="S"), state=state)
    bad = tracker.create(conn, "[기술지원] 2026-11-25 </script><b>", tags="기술지원", size="S")
    page = fieldstart.render_page("t", today=DAY)
    got = _data(page)["issues"]
    assert {k: v["id"] for k, v in got.items()} == {"2026-11-24 한빛": new, "2026-11-25 </script><b>": bad} and old != new
    assert got["2026-11-24 한빛"] == {"id": new, "key": "bb", "live": False, "href": f"/issues/{new}",
                                    "head": fieldstart.repo_state.josa(f"#{new}", "이", "가") + " 이미 있다", "say": {
                                        "aa": "관제소로 정해져 있고 아직 띄운 세션이 없다. 시작하면 Alpha 로 바꿔 띄운다."}}


def test_화면을_여는_길은_DB_에_쓰지_않고_git_을_안_부른다(conn, monkeypatch):
    _issue(conn, "repo:aa")
    before = conn.execute("PRAGMA data_version").fetchone()[0]

    def never(*a, **kw):
        raise AssertionError(f"프로세스를 띄웠다: {a}")
    monkeypatch.setattr(subprocess, "run", never)
    monkeypatch.setattr(subprocess, "Popen", never)
    assert "data-fd-data" in fieldstart.render_page("t")
    assert conn.execute("PRAGMA data_version").fetchone()[0] == before


def test_세션_등록부를_못_읽으면_이슈를_싣지_않는다(conn, tmp_path, monkeypatch):
    _issue(conn, "repo:aa")
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", os.path.join(__file__, "registry"))  # 폴더 아님 = 못 읽음(없음은 빈 목록, #20089)
    assert _data(fieldstart.render_page("t"))["issues"] == {}


def test_사외_접두가_폼과_이슈_주소에_붙는다(conn, monkeypatch):
    iid = _issue(conn, "repo:aa")
    monkeypatch.setattr(config, "BASE_PATH", "/ext")
    page = fieldstart.render_page("t", today=DAY)
    assert 'action="/ext/field/start"' in page and _data(page)["issues"]["2026-11-24 한빛"]["href"] == f"/ext/issues/{iid}"


START_B = "시작하면 관제소로 바꿔 새로 띄운다."
LEFT = " 앞 세션이 만든 파일은 옛 폴더에 남는다."
LIVE = " 여기서는 새로 띄우지 않고 이슈의 저장소만 관제소로 바꾼다. 새로 띄우는 세션부터 새 폴더에서 돈다."


@pytest.mark.parametrize("tags,ran,live,said", [
    ("repo:aa", False, None, "Alpha 로 정해져 있고 아직 띄운 세션이 없다. 시작하면 관제소로 바꿔 띄운다."),
    ("x", False, None, "저장소를 안 정했다. 시작하면 관제소로 바꿔 띄운다."),
    ("repo:aa", True, None, f"Alpha 에서 돌던 세션은 끝났다. {START_B}{LEFT}"),
    ("repo:nt", False, None, f"새것으로 정해져 있는데 지금은 거기서 세션을 못 띄운다. {START_B}"),
    ("repo:nt", True, None, f"새것으로 정해져 있는데 지금은 거기서 세션을 못 띄운다. {START_B}{LEFT}"),
    ("repo:ghost", True, None, "등록되지 않은 저장소(ghost)로 정해져 있다. 시작하면 관제소로 바꿔 띄운다."),
    ("repo:aa", True, "aa/wt", f"Alpha 에서 계속 돈다.{LIVE}"),
    ("repo:aa", True, "other", f"~/other 에서 계속 돈다.{LIVE}"),
    ("repo:aa", True, "", f"지금 세션 폴더를 못 읽었다.{LIVE}")])
def test_안내_칸의_글(conn, folders, monkeypatch, tags, ran, live, said):
    iid, sid = _issue(conn, tags), "abcd1234-1111-4222-8333-444444444444"
    if ran:
        tracker.add_session(conn, iid, "t", sid, sid[:8])
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", str(folders / "reg"))
    (folders / "reg").mkdir()
    if live is not None:
        helpers.write_session(str(folders / "reg"), sid, cwd=str(folders / live) if live else "")
        monkeypatch.setattr(sessguard, "proc_start", {4242: "100"}.get)
    got = _data(fieldstart.render_page("t"))["issues"]["2026-11-24 한빛"]
    assert got["say"]["bb"] == said and got["live"] is (live is not None)
    assert got["head"].endswith("세션이 살아 있다" if live is not None else "이미 있다")


def test_바꾸고_간_이슈에는_앞_값과_한_일을_싣는다(tok, conn, monkeypatch):
    iid = _issue(conn, "x")
    form = {"site": " 한빛 ", "date": "2026-11-24", "repo": "bb"}
    with LiveConsole() as c:
        assert c.post(fieldstart.START_PATH, form, token="tok")[:2] == (302, f"/issues/{iid}?repoed=&repoed_kind=launched")
        monkeypatch.setattr(fieldstart, "_guard", _live("deadbeef"))
        assert c.post(fieldstart.START_PATH, form, token="tok")[:2] == (302, f"/issues/{iid}")
        assert c.post(fieldstart.START_PATH, {**form, "repo": "aa", "open": "1"}, token="tok")[:2] == (
            302, f"/issues/{iid}?repoed=bb&repoed_kind=open")


def test_못_띄운_화면은_바뀐_저장소를_말한다(tok, conn, monkeypatch):
    iid = _issue(conn, "repo:aa")
    form = {"site": "한빛", "date": "2026-11-24", "repo": "bb"}
    res = [issues.LaunchResult("fail", code=502, reason="띄우지 못했다(rc=1) — 끊김"),
           issues.LaunchResult("fail", code=500, reason="확정하지 못했다", maybe=True)]
    monkeypatch.setattr(issues, "_launch_core", lambda *a: res.pop(0))
    with LiveConsole() as c:
        code, _loc, body = c.post(fieldstart.START_PATH, form, token="tok")
        assert code == 502 and "저장소는 관제소로 바뀌어 있다. 고친 뒤 다시 누르면 같은 이슈에 거기서 띄운다." in body
        assert f'href="/issues/{iid}"' in body
        repos.pick(conn, iid, "aa", where="가")
        code, _loc, body = c.post(fieldstart.START_PATH, form, token="tok")
        assert code == 500 and "저장소는 관제소로 바뀌어 있다. 세션 " in body and "다시 누르면 같은" not in body


# ── 팀 저장소 ────────────────────────────────────────────────────────────

NOW = "2026-12-05T10:00:00"


@pytest.fixture
def team(conn, monkeypatch):
    """합류한 콘솔(나는 alice) — `aa` 가 팀 저장소이고 새 이슈는 서버가 #170 을 준다. 발사는 진짜 담당 문턱을 지나고, 뜬 것은
    `(이슈, 폴더)` 로 모인다(`.launched`). `.api` 는 팀 서버 대역이다."""
    class T:
        launched, rc = [], 0
    conn.execute("UPDATE repo SET team=1 WHERE key='aa'")
    conn.commit()
    team_fixture.joined(conn)
    T.launched, T.api = [], team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": {
        "id": 170, "title": TITLE, "body": "", "state": "open", "prio": "normal", "kind": "normal", "size": "S",
        "tags": "기술지원,repo:aa", "due": None, "end_kind": "", "owner": "me", "launch_model": "", "launch_effort": "",
        "parent_id": None, "assignee": "", "created_login": "alice", "closed_login": "", "created": NOW, "updated": NOW,
        "done_at": None, "src_kind": "web", "src_detail": "", "sync_seq": 7}})

    def run(kind, payload, *, issue_id=None, **kw):
        T.launched.append((issue_id, payload["cwd"]))
        return ("nm", T.rc, "끊김" if T.rc else "backgrounded · deadbeef · stub")
    monkeypatch.setattr(dispatch, "run_claude", helpers._REAL_RUN_CLAUDE)
    monkeypatch.setattr(work, "run", run)
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    return T


def _assignee(conn, iid):
    return conn.execute("SELECT assignee FROM issue WHERE id=?", (iid,)).fetchone()[0]


def test_팀_저장소에서_시작하면_팀_번호로_만들고_담당을_넘겨받아_띄운다(team, conn, folders, site_tags):
    """사람이 누른 시작은 담당 문턱(`teamsync.launch_check`)을 지난다 — 새 팀 이슈는 담당이 비어 있어 표지가 없으면 늘 막힌다."""
    site_tags("repo:aa")
    with LiveConsole() as c:
        code, loc, body = c.post(fieldstart.START_PATH, {"site": "한빛", "date": "2026-11-24", "repo": "aa"}, token="tok")
    assert (code, loc) == (302, "/issues/170"), body
    assert team.launched == [(170, str(folders / "aa"))] and _assignee(conn, 170) == "alice"


def test_안내_칸의_팀_글(team, conn):
    said = {"팀": " 팀 이슈라 바꾼 값이 팀 서버로도 간다.",
            "옛": " 개인 저장소로 바꾸면 이 이슈의 「팀으로 올리기」가 사라진다. 팀 서버로 가는 것은 없다."}
    team_fixture.team_issue(conn, 150, title="[기술지원] 2026-11-24 팀", size="S", tags="기술지원,repo:aa")
    conn.execute("INSERT INTO issue(id,title,size,tags,created,updated) VALUES(50,'[기술지원] 2026-11-24 옛','S','기술지원,repo:aa',?,?)",
                 (NOW, NOW))
    conn.commit()
    page = fieldstart.render_page("t")
    got = _data(page)["issues"]
    assert "팀 이슈로 만든다" in page
    for name, tail in said.items():
        assert got[f"2026-11-24 {name}"]["say"]["bb"].endswith("시작하면 관제소로 바꿔 띄운다." + tail)
    conn.execute("UPDATE repo SET team=1 WHERE key='bb'")                    # 팀 저장소에서 팀 저장소로는 사라지는 것이 없다
    conn.commit()
    assert _data(fieldstart.render_page("t"))["issues"]["2026-11-24 옛"]["say"]["bb"].endswith("시작하면 관제소로 바꿔 띄운다.")


@pytest.fixture
def web():
    """사람의 콘솔 요청처럼 출처 `web` 을 심는다."""
    tracker.set_src("web", "POST /field/start", session="")
    yield
    tracker.clear_src()


def test_설정이_팀_저장소여도_개인_저장소를_고르면_개인_이슈다(team, conn, folders, site_tags, web):
    site_tags("repo:aa")
    got = fieldstart.start(conn, "한빛", "2026-11-24", repo="bb")
    assert got["issue"] > 20000 and team.api.calls == [] and team.launched == [(got["issue"], str(folders / "bb"))]


def test_남의_팀_이슈는_뜬_뒤에만_담당을_넘겨받고_바꾼_저장소가_서버로_간다(team, conn, folders, web):
    conn.execute("UPDATE repo SET team=1 WHERE key='bb'")                   # 팀 이슈는 팀 저장소 안에서만 바꾼다(#20179 판 2)
    conn.commit()
    team_fixture.team_issue(conn, 150, title=TITLE, size="S", tags="기술지원,repo:aa", assignee="bob")
    team.rc = 1
    got = fieldstart.start(conn, "한빛", "2026-11-24", repo="bb")
    assert got["failed"] and (got["issue"], got["prev"], _assignee(conn, 150)) == (150, "aa", "bob")
    sent = [r["fields"] for r in conn.execute("SELECT fields FROM sync_outbox WHERE entity='issue' AND issue_id=150")]
    assert any("tags" in f for f in sent), sent
    team.rc = 0
    got = fieldstart.start(conn, "한빛", "2026-11-24", repo="bb")
    assert got["launched"] and _assignee(conn, 150) == "alice" and team.launched[-1] == (150, str(folders / "bb"))


def test_팀_이슈를_팀_밖_저장소로는_안_바꾸고_안_띄운다(team, conn, web):
    team_fixture.team_issue(conn, 150, title=TITLE, size="S", tags="기술지원,repo:aa", assignee="alice")
    with pytest.raises(fieldstart.Refused) as e:
        fieldstart.start(conn, "한빛", "2026-11-24", repo="bb")
    assert (e.value.code, str(e.value)) == (
        409, "팀 이슈는 팀 저장소 안에서만 바꾼다 — 서버 기록은 지우지 못한다. 아무것도 바꾸지 않았다")
    assert team.launched == [] and repos.issue_tag_repo(conn, 150) == "aa" and _picks(conn, 150) == []


def test_세션이_부른_시작은_남의_담당을_넘겨받지_않는다(team, conn, web):
    team_fixture.team_issue(conn, 150, title=TITLE, size="S", tags="기술지원,repo:aa", assignee="bob")
    tracker.set_src("cli", "field-start", session="abcd1234")
    got = fieldstart.start(conn, "한빛", "2026-11-24", repo="aa")
    assert got["failed"] and team.launched == [] and _assignee(conn, 150) == "bob"


def test_issues_head_has_field_link(tok):
    with LiveConsole() as c:
        _code, flow = c.get("/issues")
        _code, lst = c.get("/issues?view=list")
    assert 'href="/field"' in flow and 'href="/field"' in lst and "기술지원 시작" in flow


# ── CLI ─────────────────────────────────────────────────────────────────


def _cli():
    import importlib.machinery
    import importlib.util
    path = os.path.join(WD, "bin", "field-start")
    loader = importlib.machinery.SourceFileLoader("field_start_cli", path)
    spec = importlib.util.spec_from_loader("field_start_cli", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_cli_parse_args():
    m = _cli()
    assert m.parse_args(["한빛", "은행"]) == ({"site": "한빛 은행", "date": "", "repo": ""}, False, "")
    assert m.parse_args(["한빛", "--repo", "bb", "--date", "2026-11-24", "--json"]) == (
        {"site": "한빛", "date": "2026-11-24", "repo": "bb"}, True, "")
    assert m.parse_args([])[2] == "사이트 이름이 없다"
    for opt in ("--date", "--repo"):
        assert m.parse_args(["x", opt])[2] == m.parse_args(["x", opt, "--json"])[2] == f"{opt} 뒤에 값이 없다"
    assert m.parse_args(["x", "--date", "11/24"])[2].startswith("날짜는")
    assert m.parse_args(["x", "--nope"])[2] == "모르는 옵션이다: --nope"


def test_cli_lines():
    m = _cli()
    base = "https://h"
    at = {"issue": 5, "bg": "abcd1234", "repo_name": "관제소", "repo_at": "관제소에서", "repo_note": "Alpha 에서 바꿈"}
    assert m.line({**at, "kept": True, "launched": True}, base) == \
        "launched #5 https://h/issues/5 · 관제소에서(Alpha 에서 바꿈) · 세션 abcd1234 · 살려 둠 켬"
    assert m.line({**at, "note": "살려 둠을 켜지 못했다 — 잠김", "launched": True}, base) == \
        "launched #5 https://h/issues/5 · 관제소에서(Alpha 에서 바꿈) · 세션 abcd1234 · 살려 둠을 켜지 못했다 — 잠김"
    assert m.line({**at, "existing": True, "live_at": "Alpha 에서", "repoed": True}, base) == \
        "existing #5 https://h/issues/5 · 세션 abcd1234 이 Alpha 에서 살아 있다 — 새로 띄우지 않았다 · 다음 세션부터 관제소"
    assert m.line({**at, "existing": True, "live_at": "", "repoed": False}, base) == \
        "existing #5 https://h/issues/5 · 세션 abcd1234 이 살아 있다 — 새로 띄우지 않았다"


def test_cli_against_live_console(tok, monkeypatch, capsys):
    m = _cli()
    with LiveConsole() as c:
        rc = m.run({"site": "한빛", "date": "2026-11-24", "repo": ""}, False, ("tok", c.base))
        out = capsys.readouterr().out.strip()
        assert rc == 0 and re.fullmatch(r"launched #\d+ \S+ · Alpha 에서\(설정 기본값\) · 세션 deadbeef · 살려 둠 켬", out), out
        rc = m.run({"site": "한빛", "date": "2026-11-24", "repo": "bb"}, False, ("tok", c.base))
        out = capsys.readouterr().out.strip()
        assert rc == 0 and " · 관제소에서(Alpha 에서 바꿈) · " in out, out
        rc = m.run({"site": "다른곳", "date": "", "repo": "ghost"}, False, ("tok", c.base))
        err = capsys.readouterr().err
        assert rc == 1 and err.strip() == "띄우지 못했다(400): 모르는 저장소다: ghost — 아무것도 만들지 않았다"


def test_cli_help_and_usage(tmp_path):
    env = dict(os.environ, WATCHDOG_OPS="http://127.0.0.1:9", WATCHDOG_TOKEN="dummy", HOME=str(tmp_path))
    r = subprocess.run([sys.executable, os.path.join(WD, "bin", "field-start"), "--help"], cwd=WD, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout.startswith("field-start — ")
    r = subprocess.run([sys.executable, os.path.join(WD, "bin", "field-start")], cwd=WD, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and "usage: field-start" in r.stderr
    r = subprocess.run([sys.executable, os.path.join(WD, "bin", "field-start"), "x"], cwd=WD, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "닿지 못했다" in r.stderr


# ── 기술지원 창 목록(이슈 #20243 판 3 작업 16·17) ────────────────────────────

NOW = datetime.datetime(2026, 11, 24, 12, 0)


def _win(conn, title, *, chat=None, state="doing"):
    iid = tracker.create(conn, title, tags="기술지원,repo:aa", owner="me", size="S")
    tracker.update(conn, iid, state=state)
    if chat:
        conn.execute("INSERT INTO issue_session_chat(issue_id,sid,mid,mode,text,created,updated) VALUES(?,?,?,?,?,?,?)",
                     (iid, "s", f"m{iid}", "send", "글", chat, chat))
        conn.commit()
    return iid


def _rows(page):
    return re.findall(r'<tr class="fw-r"[^>]*>', page)


def _fw(page):
    """창 목록 자리(`<section class="fw"` … `</section>`) — 스크립트·스타일 글과 시작 폼의 보기 목록을 뺀다."""
    return re.search(r'<section class="fw".*?</section>', page, flags=re.S).group(0)


def test_field_page_lists_windows(conn):
    """씨앗 창 셋(하나만 날짜가 지났고 글이 없다) → 정리 띠 「날짜가 지난 열린 창 1」, 표 행 셋, 채운 주 단추는 시작 폼 하나, 서브탭 칩이 켜진다."""
    old = _win(conn, "[기술지원] 2026-11-20 지난곳")
    _win(conn, "[기술지원] 2026-11-24 오늘곳", chat="2026-11-24T10:00:00")
    _win(conn, "[기술지원] 2026-11-24 둘째곳")
    page = fieldstart.render_page("t", today=DAY, now=NOW)
    assert re.search(r'data-fw-band>.*?날짜가 지난 열린 창 <b data-fw-stale-n>1</b>', page)
    assert len(_rows(page)) == 3 and "<thead>" in page
    assert page.count('class="fd-go"') == 1 and "pri" not in _fw(page)
    assert re.search(r'<a[^>]*href="/field"[^>]*aria-current="page"|<a[^>]*aria-current="page"[^>]*href="/field"', page)
    assert f'data-fw-row="{old}" data-fw-now="{old}" data-fw-close="{old}:doing" data-fw-stale' in page
    assert f'href="/issues/{old}/talk" data-fw-go>지난곳</a>' in page          # 행 누름 → 지금 세대 대화
    table = _fw(page)
    assert table.index("오늘곳") < table.index("둘째곳")                        # 마지막 글 최근 순, 글 없는 창은 끝
    assert 'class="fw-new"' in page and fieldstart.FIELD_NEW in page               # 폰 「새 기술지원 창」 줄
    # 「이 화면」 칸은 펴고 접는 줄이 아니라 늘 펴는 숨은 단추를 누른다(리뷰 M1)
    assert page.count('<button type="button" data-pact="fw-open" hidden') == 1 and 'data-pact="fw-new"' not in page
    assert fieldstart.FIELD_ACTS[0][3] == "fw-open"


def test_field_page_empty(conn):
    """창이 하나도 없으면 띠·표 머리 없이 빈 꼴 한 줄 — 시작 폼은 그대로 선다."""
    page = fieldstart.render_page("t", today=DAY, now=NOW)
    assert "data-fw-band" not in _fw(page) and "<thead>" not in page and not _rows(page)
    assert f"<p>{fieldstart.FIELD_EMPTY}.</p>" in page and "data-field" in page


def test_field_page_closed_section_and_generations(conn):
    """닫힌 창은 「닫힘 n」 구획에(다시 열기 단추), 이어받은 세대는 한 줄에 「2세대」로 접히고 그 줄은 지금 세대를 연다."""
    root = _win(conn, "[기술지원] 2026-11-22 이어곳")
    kid = tracker.create(conn, "이어곳 이어받기", tags="기술지원,repo:aa", owner="me", size="S", parent_id=root)
    tracker.update(conn, root, state="done")
    gone = _win(conn, "[기술지원] 2026-11-10 끝난곳", state="done")
    page = fieldstart.render_page("t", today=DAY, now=NOW)
    assert f'data-fw-row="{root}" data-fw-now="{kid}" data-fw-close="{kid}:open"' in page and " · 2세대</span>" in page
    closed = page.split("<tbody data-fw-closed>")[1]
    assert f'data-fw-row="{gone}"' in closed and "닫힘 <span data-fw-closed-n>1</span>" in closed and "data-fw-reopen" in closed
    assert f'data-fw-row="{root}"' not in closed


def test_field_page_list_failure_keeps_the_form(conn, monkeypatch):
    """흐름 재료를 못 모으면 목록 자리에 경고 상자 하나 — 시작 폼은 산다."""
    import flow

    def boom(*a, **k):
        raise RuntimeError("세션 목록 고장")
    monkeypatch.setattr(flow, "collect", boom)
    page = fieldstart.render_page("t", today=DAY, now=NOW)
    assert "기술지원 창 목록을 모으지 못했다" in page and "세션 목록 고장" in page and "data-field" in page and "<section class=\"fw\"" not in page


def test_pick_form_prechecks_the_pick_windows(conn):
    """고르기 꼴(작업 17) — 지난 열린 창만 체크 칸이 있고, 미리 고른 칸 수가 `pick`(24시간 사람 글 없음) 수와 같다."""
    _win(conn, "[기술지원] 2026-11-20 조용한곳")                              # 지남·글 없음 → 미리 고름
    _win(conn, "[기술지원] 2026-11-21 쓰는곳", chat="2026-11-24T09:00:00")    # 지남·오늘 글 → 칸만
    _win(conn, "[기술지원] 2026-11-19 묵은곳", chat="2026-11-22T09:00:00")    # 지남·이틀 전 글 → 미리 고름
    _win(conn, "[기술지원] 2026-11-24 오늘곳")                                # 오늘 창 → 칸 없음
    page = fieldstart.render_page("t", today=DAY, now=NOW)
    boxes = re.findall(r'<input type="checkbox" class="fw-cb"[^>]*>', page)
    assert len(boxes) == 3 and sum(" checked" in b for b in boxes) == 2
    assert "data-fw-confirm" in page and "data-fw-pick" in page


def test_띄웠는지_모르면_실패가_아니라_모름으로_적는다(conn):
    def lost(conn, iid, row, opts, prompt):
        return issues.LaunchResult("fail", code=500, maybe=True, unsure=True, reason=f"{issues.LAUNCH_UNSURE_VERB} — w1: 끊겼다")
    got = fieldstart.start(conn, "한빛", "2026-11-24", launch=lost, guard=_free)
    texts = [r[0] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=?", (got["issue"],))]
    assert f"{issues.LAUNCH_UNSURE_HEAD} w1: 끊겼다" in texts and not any(t.startswith(issues.LAUNCH_FAIL_HEAD) for t in texts)
