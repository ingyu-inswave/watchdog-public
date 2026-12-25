"""저장소 고르기(이슈 #20028 판 2 작업 1) — 저장(`repos.pick`), 발사 문(`repos.launch_cwd`)의 신뢰, 산 세션의 폴더, 공용 부품(`repo_pick`),
`POST /issues/<N>/repo`. 설계는 `specs/2026-12-07-repos-screen-mockups/` 와 그 아래 `pan2/` 의 `decisions.md`."""
import http.client
import json
import re
import sqlite3
import urllib.parse

import pytest

import config
import console
import fieldstart
import helpers
import icon_scan
import repo_pick
import repo_state
import repo_suggest
import repos
import screensend
import sessguard
import team_fixture
import teamsync
import tracker
import ui
from helpers import LiveConsole, write_session

TOKEN = "repo-pick-token"
SID = "abcd1234-1111-4222-8333-444444444444"


def label(conn, key, name):
    repos.store_probe(conn, "local", key, {"sha": "abc1234", "error": "", "trusted": True, "text":
                      f'schema = 1\n[repo]\nlabel = "{name}"\nbase = "main"\n[gate]\ncmd = ["bin/t"]\n'})


@pytest.fixture
def w(tmp_path, monkeypatch):
    """저장소 다섯 — `aa`(이름 「Alpha」, `MERGE_REPO_DEFAULT` — 이슈 판정은 안 따른다), `bb`(「관제소」), `off`(꺼짐), `nt`(신뢰 없음), `aa-fork`(폴더 이름이 `aa` 로 시작)."""
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "aa")
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(repos, "launch_cwd", helpers._REAL_LAUNCH_CWD)
    monkeypatch.setenv("HOME", str(tmp_path))
    conn = tracker.connect()
    for key, name in (("aa", "Alpha"), ("bb", "관제소"), ("off", "꺼진것"), ("nt", "새것"), ("aa-fork", "Alpha-fork")):
        (tmp_path / key).mkdir()
        repos.add(conn, key, github=f"own/{key}", base="main")
        repos.bind(conn, key, "local", str(tmp_path / key))
        label(conn, key, name)
    repos.set_enabled(conn, "off", False)
    (tmp_path / ".claude.json").write_text(json.dumps({"projects": {
        str(tmp_path / k): {"hasTrustDialogAccepted": True} for k in ("aa", "bb", "off", "aa-fork")}}), encoding="utf-8")
    yield conn
    conn.close()


def issue(conn, tags=""):
    iid = tracker.create(conn, f"고르기 시험 {tags}", size="S", tags=tags)
    assert iid
    return iid


def tags(conn, iid):
    return tracker.get(conn, iid)["tags"]


def picked_logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith("[저장소]")]


# ── 저장 ──────────────────────────────────────────────────────────────

def test_저장소_태그만_갈아_끼운다(w):
    iid = issue(w, "관제소,repo:aa,wait:push,repo:off")
    assert repos.pick(w, iid, "bb", where="이슈 화면에서 골랐다") == {"prev": "aa", "key": "bb", "changed": True}
    assert tags(w, iid) == "관제소,repo:bb,wait:push" and repos.repo_key_for(w, iid) == "bb"
    assert picked_logs(w, iid) == ["[저장소] Alpha → 관제소 — 이슈 화면에서 골랐다"]


def test_안_고른_이슈에_붙이고_안_고름으로_뗀다(w):
    iid = issue(w, "관제소")
    assert repos.pick(w, iid, "bb", where="가") == {"prev": "", "key": "bb", "changed": True}
    assert tags(w, iid) == "관제소,repo:bb"
    assert repos.pick(w, iid, "", where="나") == {"prev": "bb", "key": "", "changed": True}
    assert tags(w, iid) == "관제소"
    assert picked_logs(w, iid) == ["[저장소] 관제소 → 안 정함 — 나", "[저장소] 안 정함 → 관제소 — 가"]   # 전체 기본(aa)을 부르지 않는다


def in_project(conn, iid, key):
    """`key` 를 기본으로 정한 프로젝트에 이슈를 잇는다."""
    tracker.project_create(conn, "pj", "프로젝트")
    repos.set_default(conn, "pj", key)
    assert tracker.set_issue_projects(conn, iid, [tracker.project_get(conn, "pj")["id"]])


def test_안_고름의_이름은_프로젝트_기본이_먼저다(w):
    iid = issue(w, "repo:aa")
    in_project(w, iid, "bb")
    repos.pick(w, iid, "", where="가")
    assert picked_logs(w, iid) == ["[저장소] Alpha → 안 고름(관제소) — 가"]


@pytest.mark.parametrize("had,key", [("repo:aa,x", "aa"), ("x", ""), ("repo:nt", "nt"), ("repo:ghost", "ghost")])
def test_같은_값이면_아무것도_안_쓴다(w, had, key):
    """지금 값이 못 띄우는 저장소나 모르는 키여도 거절이 아니다 — 바꾸는 것이 없다."""
    iid = issue(w, had)
    w.execute("UPDATE issue SET updated='2026-01-01T00:00:00' WHERE id=?", (iid,))
    w.commit()
    assert repos.pick(w, iid, key, where="가") == {"prev": key, "key": key, "changed": False}
    row = tracker.get(w, iid)
    assert (row["tags"], row["updated"], picked_logs(w, iid)) == (had, "2026-01-01T00:00:00", [])


@pytest.mark.parametrize("key,code,name,why", [
    ("ghost", 400, "ghost", "등록되지 않은 저장소다"), ("off", 409, "꺼진것", "꺼져 있다"), ("nt", 409, "새것", "폴더 신뢰가 없다")])
def test_모르는_키와_못_띄우는_저장소는_거절한다(w, key, code, name, why):
    iid = issue(w, "repo:aa")
    with pytest.raises(repos.PickRefused) as e:
        repos.pick(w, iid, key, where="가")
    assert (e.value.code, e.value.name, e.value.why) == (code, name, why)
    assert tags(w, iid) == "repo:aa" and picked_logs(w, iid) == [] and not w.in_transaction


def no_repo(tmp_path, monkeypatch, *, trust):
    """중립 작업 폴더(이슈 #20179)를 임시 자리로 두고, `trust` 면 `.claude.json` 에 그 자리의 신뢰를 더한다."""
    path = str(tmp_path / "no-repo")
    monkeypatch.setattr(config, "NEUTRAL_DIR", path)
    if trust:
        cj = tmp_path / ".claude.json"
        data = json.loads(cj.read_text(encoding="utf-8"))
        data["projects"][path] = {"hasTrustDialogAccepted": True}
        cj.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_저장소_없음을_고른다(w, tmp_path, monkeypatch):
    """`none` 은 등록 행이 없어도 모르는 키(400)가 아니다 — 고르면 `repo:none` 이 붙고 로그는 「저장소 없음」이라 부르며,
    세션은 중립 작업 폴더에서 뜬다."""
    path = no_repo(tmp_path, monkeypatch, trust=True)
    repos.check_pick(w, repos.NO_REPO)
    iid = issue(w, "관제소,repo:aa")
    assert repos.pick(w, iid, repos.NO_REPO, where="가") == {"prev": "aa", "key": "none", "changed": True}
    assert tags(w, iid) == "관제소,repo:none" and repos.launch_cwd(w, iid) == path
    assert picked_logs(w, iid) == ["[저장소] Alpha → 저장소 없음 — 가"]
    repos.pick(w, iid, "aa", where="나")
    assert picked_logs(w, iid)[0] == "[저장소] 저장소 없음 → Alpha — 나"


def test_저장소_없음도_폴더_신뢰가_없으면_못_고른다(w, tmp_path, monkeypatch):
    no_repo(tmp_path, monkeypatch, trust=False)
    iid = issue(w, "repo:aa")
    with pytest.raises(repos.PickRefused) as e:
        repos.pick(w, iid, repos.NO_REPO, where="가")
    assert (e.value.code, e.value.name, e.value.why) == (409, "저장소 없음", "폴더 신뢰가 없다")
    assert tags(w, iid) == "repo:aa" and picked_logs(w, iid) == []


def test_저장소_없음_이슈를_못_띄우면_그_이름으로_거절한다(w, tmp_path, monkeypatch):
    """`check_launch` 도 `check_pick` 처럼 표지 키를 「저장소 없음」이라 부른다 — 날 키 `none` 을 사람에게 보이지 않는다."""
    no_repo(tmp_path, monkeypatch, trust=False)
    iid = issue(w, "repo:none")
    with pytest.raises(repos.PickRefused) as e:
        repos.check_launch(w, iid)
    assert (e.value.code, e.value.key, e.value.name, e.value.why) == (409, repos.NO_REPO, repos.NO_REPO_NAME, "폴더 신뢰가 없다")


def test_안_정한_이슈를_못_띄우면_안_정함이라_부른다(w):
    """꼬리표·프로젝트 기본이 없는 이슈 — 전체 기본(aa)이 띄울 수 있어도 「안 정함」으로 거절한다(이슈 #20179 판 2). 사람 앞 길이라
    카드 없이 「저장소를 먼저 고른다」이고 이슈 규칙의 거절이라 글 그대로 보인다(작업 2, 갈림길 2)."""
    with pytest.raises(repos.PickRefused) as e:
        repos.check_launch(w, issue(w, "관제소"))
    assert (e.value.code, e.value.key, e.value.name, e.value.why, e.value.rule) == (
        409, "", repos.UNDECIDED_NAME, repos.PICK_FIRST, True)
    assert repos.UNDECIDED_NAME == "안 정함"
    assert repo_pick.refusal_text(e.value, "아무것도 띄우지 않았다") == "저장소를 안 정한 이슈다 — 저장소를 먼저 고른다. 아무것도 띄우지 않았다"


def test_거절_까닭은_화면_판정과_같은_말이다(w, tmp_path):
    (tmp_path / "bb").rmdir()
    repos.add(w, "un", github="own/un", base="main")
    judged = {j["key"]: j for j in repo_state.judge_all(w)}
    for key in ("off", "nt", "bb", "un"):
        with pytest.raises(repos.NoLaunchRepo) as e:
            repos.launch_path(w, key)
        assert e.value.why == judged[key]["caps"]["session"]["text"] and not judged[key]["can_launch"]


def test_없는_이슈는_404(w):
    with pytest.raises(repos.PickRefused) as e:
        repos.pick(w, 99999, "aa", where="가")
    assert e.value.code == 404


@pytest.mark.parametrize("before", ["nt", "ghost"])
def test_되돌리기는_바꾸기_전_값이면_못_띄워도_되돌린다(w, before):
    iid = issue(w, f"a,repo:{before},b")
    repos.pick(w, iid, "bb", where="가")
    assert repos.pick(w, iid, before, where="되돌렸다", undo=True) == {"prev": "bb", "key": before, "changed": True}
    assert tags(w, iid) == f"a,repo:{before},b"


def test_되돌리기도_앞_값이_아니면_거절한다(w):
    iid = issue(w, "repo:aa")
    repos.pick(w, iid, "bb", where="가")
    for key in ("nt", "ghost"):
        with pytest.raises(repos.PickRefused):
            repos.pick(w, iid, key, where="되돌렸다", undo=True)
    assert tags(w, iid) == "repo:bb"


def test_되돌리기_태그_없음으로(w):
    iid = issue(w, "x")
    got = repos.pick(w, iid, "bb", where="가")
    repos.pick(w, iid, got["prev"], where="되돌렸다", undo=True)
    assert tags(w, iid) == "x"


# ── 다시 고르기의 서버 규칙(이슈 #20179 판 2 작업 3) ───────────────────

MERGE_WAITING = "머지 요청이 줄에 서 있다 — 머지되거나 빠진 뒤 바꾼다"
TEAM_ONLY = "팀 이슈는 팀 저장소 안에서만 바꾼다 — 서버 기록은 지우지 못한다"


def queued(conn, iid, state="waiting"):
    conn.execute("INSERT INTO merge_request(issue_id, repo, branch, state, created, updated) VALUES(?,?,?,?,?,?)",
                 (iid, "aa", f"wt-{iid}-{state}", state, "t", "t"))
    conn.commit()


@pytest.mark.parametrize("state", tracker.MERGE_OPEN_STATES)
def test_머지_요청이_줄에_서_있으면_못_바꾼다(w, state):
    iid = issue(w, "repo:aa")
    repos.pick(w, iid, "bb", where="가")
    queued(w, iid, state)
    for key, undo in (("aa-fork", False), ("", False), (repos.NO_REPO, False), ("aa", True)):    # 되돌리기에도 같다
        with pytest.raises(repos.PickRefused) as e:
            repos.pick(w, iid, key, where="되돌렸다" if undo else "가", undo=undo)
        assert (e.value.code, e.value.why, e.value.rule) == (409, MERGE_WAITING, True)
    assert tags(w, iid) == "repo:bb" and len(picked_logs(w, iid)) == 1
    assert repos.pick(w, iid, "bb", where="가")["changed"] is False                            # 같은 값은 쓸 것이 없다


@pytest.mark.parametrize("state", ["merged", "rejected", "failed"])
def test_줄을_떠난_머지_요청은_막지_않는다(w, state):
    iid = issue(w, "repo:aa")
    queued(w, iid, state)
    queued(w, issue(w, "repo:aa"))                                                             # 남의 이슈 요청은 상관없다
    assert repos.pick(w, iid, "bb", where="가")["changed"] and tags(w, iid) == "repo:bb"


def test_팀_이슈는_팀_저장소_안에서만_바꾼다(team):
    for key in ("bb", "aa-fork", repos.NO_REPO, ""):                                          # 비팀·저장소 없음·안 정함
        with pytest.raises(repos.PickRefused) as e:
            repos.pick(team, 150, key, where="가")
        assert (e.value.code, e.value.key, e.value.why, e.value.rule) == (409, key, TEAM_ONLY, True)
    assert tags(team, 150) == "repo:aa" and picked_logs(team, 150) == []
    team.execute("UPDATE repo SET team=1 WHERE key='aa-fork'")
    team.commit()
    assert repos.pick(team, 150, "aa-fork", where="가")["changed"] and tags(team, 150) == "repo:aa-fork"
    assert repos.pick(team, 150, "aa", where="되돌렸다", undo=True)["changed"]
    team.execute("UPDATE repo SET team=1 WHERE key='nt'")
    team.commit()
    with pytest.raises(repos.PickRefused) as e:                                                 # 팀 저장소여도 못 띄우면 그 까닭이다
        repos.pick(team, 150, "nt", where="가")
    assert (e.value.code, e.value.why, e.value.rule) == (409, "폴더 신뢰가 없다", False)


def test_팀_이슈의_되돌리기도_팀_저장소_밖으로는_안_간다(team):
    """규칙이 서기 전에 비팀 저장소로 옮긴 팀 이슈 — 팀 저장소로는 고르고, 옛 비팀 값으로 되돌리지는 못한다."""
    team.execute("UPDATE issue SET tags='repo:bb' WHERE id=150")
    team.commit()
    repos.pick(team, 150, "aa", where="가")
    with pytest.raises(repos.PickRefused) as e:
        repos.pick(team, 150, "bb", where="되돌렸다", undo=True)
    assert (e.value.code, e.value.why) == (409, TEAM_ONLY) and tags(team, 150) == "repo:aa"


def test_팀_이슈가_아니면_팀_규칙이_안_걸린다(team):
    assert repos.pick(team, 50, "bb", where="가")["changed"]                                  # 전환 전 번호
    mine = issue(team, "repo:aa")
    assert repos.pick(team, mine, "bb", where="가")["changed"]                                # 개인 번호
    assert repos.pick(team, 51, "", where="가")["changed"]                                    # 팀 번호 부모의 옛 자식


def test_팀_이슈가_고를_수_있는_저장소(team):
    """결정 카드(작업 2)가 보기로 쓰는 값 — 팀 이슈면 팀 저장소 키(등록 순), 아니면 None(제한 없음)."""
    assert repos.team_pick_keys(team, 150) == ["aa"]
    assert repos.team_pick_keys(team, 50) is None and repos.team_pick_keys(team, issue(team, "x")) is None
    team.execute("UPDATE repo SET team=1 WHERE key IN ('nt','bb')")
    assert repos.team_pick_keys(team, 150) == ["aa", "bb", "nt"]


def test_합류하지_않은_콘솔은_팀_규칙이_없다(w):
    iid = issue(w, "repo:aa")
    assert repos.team_pick_keys(w, iid) is None
    assert repos.pick(w, iid, "", where="가")["changed"]


# ── 발사 문의 신뢰 ────────────────────────────────────────────────────

def test_신뢰_없는_폴더에서는_띄우지_않는다(w, tmp_path):
    iid = issue(w, "repo:nt")
    with pytest.raises(repos.NoLaunchRepo) as e:
        repos.launch_cwd(w, iid)
    assert str(e.value).startswith("저장소 nt 의 폴더 신뢰가 없다") and str(tmp_path / "nt") in str(e.value)
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"projects": {str(tmp_path / "nt"): {"hasTrustDialogAccepted": True}}}), encoding="utf-8")
    assert repos.launch_cwd(w, iid, claude_json=str(other)) == str(tmp_path / "nt")


def test_쓰는_중에_읽은_신뢰_파일은_한_번_더_읽는다(w, tmp_path, monkeypatch):
    p = tmp_path / ".claude.json"
    whole, waits = p.read_text(encoding="utf-8"), []
    p.write_text(whole[:20], encoding="utf-8")
    monkeypatch.setattr(repos.time, "sleep", lambda s: waits.append(s) or p.write_text(whole, encoding="utf-8"))
    assert repos.launch_path(w, "aa") and waits == [repos.TRUST_RETRY_S]
    p.unlink()
    waits.clear()
    with pytest.raises(repos.NoLaunchRepo):          # 없는 파일은 기다리지 않는다
        repos.launch_path(w, "aa")
    assert waits == []


def test_등록되지_않은_키였어도_바꾸고_왔다고_말한다(w):
    iid = issue(w, "repo:gone")
    repos.pick(w, iid, "bb", where=repo_pick.WHERE_FIELD)
    assert 'data-undo="gone"' in repo_pick.moved_note(w, iid, "gone", "open", "T")
    assert repos.pick(w, iid, "gone", where=repo_pick.WHERE_UNDO, undo=True)["changed"]
    iid = issue(w, "repo:aa")
    repos.pick(w, iid, "bb", where=repo_pick.WHERE_FIELD)
    assert repo_pick.moved_note(w, iid, "Alpha", "open", "T") == ""      # 키 자리에 이름이 온 주소


def test_팀을_떠난_콘솔의_팀_이슈는_까닭을_말한다(w, monkeypatch):
    def no(*a, **k):
        raise sqlite3.IntegrityError("팀 이슈는 고칠 수 없다")
    monkeypatch.setattr(repos, "pick", no)
    code, got = repo_pick.handle_post(issue(w), {"key": ["bb"]})
    assert code == 409 and got["toast"] == "저장하지 못했다 — 팀 이슈는 고칠 수 없다. 아무것도 바꾸지 않았다"


def test_다른_PC_의_신뢰는_여기서_안_잰다(w, monkeypatch):
    """그 PC 가 알려 온 것으로 본다(이슈 #20676)."""
    repos.bind(w, "nt", "other", "/no/such/remote")
    monkeypatch.setattr(repos, "trusted", lambda *a: pytest.fail("이 PC 의 신뢰를 쟀다"))
    monkeypatch.setattr(repos.mirror, "places", lambda pc: (frozenset({"/no/such/remote"}),) * 2)
    assert repos.launch_cwd(w, issue(w, "repo:nt"), executor_id="other") == "/no/such/remote"


# ── 산 세션의 폴더 ────────────────────────────────────────────────────

def test_등록부의_폴더를_함께_싣는다(w, monkeypatch, tmp_path):
    monkeypatch.setattr(sessguard, "proc_start", lambda pid: "100")
    iid = issue(w, "repo:aa")
    tracker.add_session(w, iid, "s", "", SID[:8])
    write_session(sessguard.root(), SID, cwd=str(tmp_path / "aa"))
    rows = sessguard.registry_rows()
    assert [r["cwd"] for r in rows] == [str(tmp_path / "aa")]
    assert [r["cwd"] for r in sessguard.live_bound(w, iid, rows)] == [str(tmp_path / "aa")]
    write_session(sessguard.root(), SID)
    assert [r["cwd"] for r in sessguard.registry_rows()] == [""]
    slim = [{"bg": SID[:8], "sid": SID, "status": ""}]                    # 세션 목록이 주는 꼴(`sessionlist.live_rows`)에는 폴더가 없다
    assert [r["cwd"] for r in sessguard.live_bound(w, iid, slim)] == [""]


def state(conn, iid, live=None):
    return repo_pick.state(conn, tracker.get(conn, iid), repo_state.judge_all(conn), live)


@pytest.mark.parametrize("cwd,key,shown", [
    ("aa", "aa", "~/aa"), ("aa/.claude/worktrees/x", "aa", "~/aa"), ("aa-fork", "aa-fork", "~/aa-fork"),
    ("aa-fork/sub", "aa-fork", "~/aa-fork"), ("aa-other", "", "~/aa-other"), ("off/z", "off", "~/off"), ("", "", "")])
def test_산_세션의_저장소는_품는_폴더로_안다(w, tmp_path, cwd, key, shown):
    """세션은 저장소 안 워크트리로 옮겨 다니고, 폴더 이름이 겹쳐도(`aa`·`aa-fork`) 남의 저장소가 아니다."""
    live = [{"bg": "b1", "sid": SID, "status": "busy", "busy": True, "cwd": str(tmp_path / cwd) if cwd else ""}]
    got = state(w, issue(w, "repo:bb"), live)["live"]
    assert (got["bg"], (got["repo"] or {"key": ""})["key"], got["path"]) == ("b1", key, shown)


def test_산_세션이_없거나_못_읽었으면_빈다(w):
    iid = issue(w, "repo:bb")
    assert state(w, iid, [])["live"] is None and state(w, iid)["live"] is None


def test_겹쳐_묶인_폴더는_안쪽이_이기고_심링크도_푼다(w, tmp_path):
    inner = tmp_path / "aa" / "inner"
    inner.mkdir()
    (tmp_path / "ln").symlink_to(tmp_path / "bb")
    for key, path in (("nt", inner), ("off", tmp_path / "ln"), ("bb", tmp_path / "gone")):
        repos.bind(w, key, "local", str(path))
    judged = repo_state.judge_all(w)
    assert repo_pick.repo_at(str(inner / "deep"), judged)["key"] == "nt"
    assert repo_pick.repo_at(str(tmp_path / "bb" / "x"), judged)["key"] == "off"


@pytest.mark.parametrize("word,ro,ga", [
    ("관제소", "관제소로", "관제소가"), ("새것", "새것으로", "새것이"), ("서울", "서울로", "서울이"), ("Alpha", "Alpha 로", "Alpha 가"),
    ("claude-home", "claude-home 으로", "claude-home 이"), ("portal", "portal 로", "portal 이"), ("#2428", "#2428 로", "#2428 이")])
def test_이름_뒤_조사(word, ro, ga):
    assert (repo_state.josa(word, "으로", "로"), repo_state.josa(word, "이", "가")) == (ro, ga)


# ── 지금 값과 출처 ────────────────────────────────────────────────────

def test_출처_셋(w):
    mine, proj, dflt, ghost = issue(w, "repo:bb"), issue(w), issue(w, "x"), issue(w, "repo:ghost")
    in_project(w, proj, "bb")
    sts = [state(w, i) for i in (mine, proj, dflt, ghost)]
    assert [(s["key"], s["picked"], s["source"]) for s in sts] == [
        ("bb", "bb", "issue"), ("bb", "", "project"), ("", "", "undecided"), ("ghost", "ghost", "issue")]
    assert sts[0]["repo"]["name"] == "관제소" and sts[3]["repo"] is None
    assert [repo_pick.origin_text(s) for s in sts] == [
        "이 이슈에서 고른 값이다.", "고른 적이 없어 프로젝트 기본 관제소에서 뜬다.", "고른 적이 없고 저장소를 안 정했다.",
        "등록되지 않은 저장소(ghost)로 정해져 있다."]


def sent(conn, project=True, src=tracker.SCREEN_SEND_SRC):
    """화면 보내기로 온 이슈(이슈 #20110) — 팀 프로젝트 「관제소」에 묶이고 저장소 태그가 없다."""
    iid = tracker.create(conn, "목록이 안 보인다", size="S", src=src)
    if project:
        if not tracker.project_get(conn, screensend.PROJECT):
            tracker.project_create(conn, screensend.PROJECT, "관제소")
        assert tracker.set_issue_projects(conn, iid, [tracker.project_get(conn, screensend.PROJECT)["id"]])
    return iid


def test_화면_요청은_관제소_저장소에서_뜬다(w, monkeypatch, tmp_path):
    """받은 화면 요청 — 저장소 태그와 프로젝트 기본이 없으면 관제소가 든 저장소다. 시트의 글과 뜨는 폴더와 세는 수가 같다."""
    monkeypatch.setattr(config, "SELF_REPO", ("bb", ""))
    iid, n = sent(w), repos.unpicked_open(w)
    st = state(w, iid)
    assert (st["key"], st["source"], st["picked"], repos.repo_key_for(w, iid)) == ("bb", "self", "", "bb")
    assert repos.launch_cwd(w, iid) == str(tmp_path / "bb") and n == 0                         # 전체 기본으로 오는 이슈가 아니다
    assert repo_pick.origin_text(st) == "고른 적이 없어 화면 보내기 기본 관제소에서 뜬다."
    assert repo_pick._none_text(st["base"]) == "화면 보내기 기본 관제소에서 뜬다"
    repos.pick(w, iid, "aa", where="가")                                                          # 고른 것이 이긴다
    assert (state(w, iid)["key"], state(w, iid)["base"]["key"]) == ("aa", "bb") and picked_logs(w, iid) == ["[저장소] 안 고름(관제소) → Alpha — 가"]
    repos.pick(w, iid, "", where="나")
    repos.set_default(w, screensend.PROJECT, "aa-fork")                                           # 프로젝트 기본도 이긴다
    assert (state(w, iid)["key"], state(w, iid)["source"]) == ("aa-fork", "project")


def test_화면_요청이_아니면_안_정함이다(w, monkeypatch):
    """같은 프로젝트의 다른 이슈, 프로젝트에 안 묶인 화면 요청, 관제소 저장소를 등록하지 않은 콘솔은 「안 정함」이다(이슈 #20179 판 2)."""
    monkeypatch.setattr(config, "SELF_REPO", ("bb", ""))
    ids = [sent(w, src=("web", "새 이슈 판")), sent(w, project=False)]
    assert [(state(w, i)["key"], state(w, i)["source"]) for i in ids] == [("", "undecided")] * 2 and repos.unpicked_open(w) == 2
    monkeypatch.setattr(config, "SELF_REPO", ("", ""))
    iid = sent(w)
    assert (state(w, iid)["key"], state(w, iid)["source"]) == ("", "undecided") and repos.unpicked_open(w) == 3


def test_기본이_못_띄우거나_없으면_뜬다고_하지_않는다(w, monkeypatch):
    iid = issue(w)
    st = state(w, iid)                                                           # 전체 기본(aa)은 띄울 수 있어도 안 따른다
    assert (st["key"], st["repo"]) == ("", None) and repo_pick.origin_text(st) == "고른 적이 없고 저장소를 안 정했다."
    assert repo_pick.blocked(st) == "세션 못 띄움 · 저장소를 안 정했다"
    in_project(w, iid, "nt")
    assert repo_pick.origin_text(state(w, iid)) == "고른 적이 없어 프로젝트 기본 새것으로 정해져 있다."


def test_기술지원_시작이_정한_값인가(w):
    assert repo_pick.FIELD_TAG == fieldstart.FIELD_TAG
    iid = issue(w, f"{fieldstart.FIELD_TAG},repo:aa")
    assert state(w, iid)["field"] and repo_pick.origin_text(state(w, iid)) == "기술지원을 시작할 때 정해졌다."
    repos.pick(w, iid, "bb", where=repo_pick.WHERE_ISSUE)
    assert not state(w, iid)["field"]
    repos.pick(w, iid, "aa", where=repo_pick.WHERE_FIELD)
    assert state(w, iid)["field"]
    assert not state(w, issue(w, "repo:aa"))["field"] and not state(w, issue(w, fieldstart.FIELD_TAG))["field"]


# ── 팀 ────────────────────────────────────────────────────────────────

@pytest.fixture
def team(w):
    """합류한 콘솔 — `aa` 가 팀 저장소다. #50 은 전환 전 번호, #150 은 팀 번호, #51 은 #150 의 자식."""
    w.execute("UPDATE repo SET team=1 WHERE key='aa'")
    w.execute("INSERT INTO issue(id,title,size,tags,parent_id,created,updated) VALUES(150,'팀','S','repo:aa',NULL,'t','t'),"
              "(50,'옛','S','repo:aa',NULL,'t','t'),(51,'옛 자식','S','repo:aa',150,'t','t')")
    w.commit()
    team_fixture.joined(w)
    return w


def test_팀_번호_이슈는_바꾼_태그가_서버로_갈_줄에_선다(team):
    team.execute("UPDATE repo SET team=1 WHERE key='bb'")                    # 팀 이슈는 팀 저장소 안에서만 바꾼다(작업 3)
    team.commit()
    repos.pick(team, 150, "bb", where="가")
    got = [tuple(r) for r in team.execute("SELECT * FROM sync_outbox")]
    assert any("tags" in str(r) for r in got), got


def test_개인_이슈가_팀_조건을_얻으면_로그가_선다(team):
    iid = issue(team, "repo:bb")
    repos.pick(team, iid, "aa", where="가")
    assert teamsync.GAINED_LOG in [r["text"] for r in tracker.logs(team, iid)]


def test_팀_글(team):
    origin = {i: repo_pick.origin_text(state(team, i)) for i in (50, 51, 150)}
    assert origin[150] == "이 이슈에서 고른 값이다. 팀 이슈라 바꾼 값이 팀 서버로도 간다. 팀 저장소 안에서만 바꾼다."
    assert origin[50] == ("이 이슈에서 고른 값이다. 개인 저장소로 바꾸면 이 이슈의 「팀으로 올리기」가 사라진다."
                          " 팀 서버로 가는 것은 없다.")
    assert origin[51] == "이 이슈에서 고른 값이다."                          # 부모가 팀 번호라 조건이 안 사라진다
    repos.pick(team, 50, "bb", where="가")
    assert repo_pick.origin_text(state(team, 50)) == "이 이슈에서 고른 값이다."


def test_팀_꼬리는_자리마다_다르다(team):
    assert state(team, 50)["tails"] == {"aa": "팀 저장소"}                    # 전환 전 번호는 머지도 된다
    mine = issue(team, "x")
    assert mine > 20000 and state(team, mine)["tails"] == {"aa": "팀 저장소 · 머지하려면 팀으로 올린다"}
    assert state(team, 150)["tails"] == {"aa": "팀 저장소"}
    assert state(team, 150)["locks"] == {k: repo_pick.TEAM_LOCK for k in ("bb", "off", "nt", "aa-fork", "none", "")}   # 잠긴 까닭(작업 3)
    assert state(team, 50)["locks"] == {} and state(team, mine)["locks"] == {}
    assert repo_pick.team_tails(team, repo_state.judge_all(team)) == {"aa": "팀 이슈로 만든다"}


def test_저장소_없음은_팀_저장소_키로_세지_않는다():
    """「저장소 없음」 표지는 저장소가 아니다 — 콘솔(`teamsync._repo_keys`)도 서버(`server.api.tag_repos`, 콘솔 모듈을
    import 하지 않아 글자 그대로 비교한다)도 키로 세지 않는다(이슈 #20179)."""
    from server import api
    tags_ = "관제소, repo:none ,repo:aa,repo:none"
    assert teamsync._repo_keys(tags_) == ["aa"]
    assert api.tag_repos(tags_) == ["aa"]
    assert teamsync._repo_keys("repo:none") == [] and api.tag_repos("repo:none") == []


def test_저장소_없음_표지는_대소문자를_가리지_않고_none_으로_읽는다():
    """`repo:None`·`repo:NONE` 도 「저장소 없음」이다 — 키 정규식이 대소문자를 가리지 않아 거르기가 어긋나던 자리(이슈 #20179).
    다른 키는 그대로 둔다. 서버(`api.tag_repos`)도 글자 비교로 같게 거른다."""
    from server import api
    assert repos.tag_repo("repo:None") == repos.NO_REPO and repos.tag_repo("x, repo:NONE ") == repos.NO_REPO
    assert repos.tag_repo("repo:Edge") == "Edge" and repos.tag_repo("repo:none") == "none"
    assert teamsync._repo_keys("repo:None,repo:aa,repo:NONE") == ["aa"]
    assert api.tag_repos("repo:None,repo:aa,repo:NONE") == ["aa"]


def test_저장소_거절_글이_저장소_없음을_알린다():
    text = repos.missing_repo_refusal("앞머리")
    assert "--repo none" in text and repos.NO_REPO_NAME in text and "저장소 키:" in text, text


def test_합류하지_않았으면_팀_글이_없다(w):
    st = state(w, issue(w, "repo:aa"))
    assert (st["tails"], st["team_issue"], st["loses_team"]) == ({}, False, False)
    assert repo_pick.team_tails(w, repo_state.judge_all(w)) == {}


# ── 목록 ──────────────────────────────────────────────────────────────

def items(html):
    """`(값, 이름, 둘째 줄, 고름, 잠금)` 목록."""
    out = []
    for li in re.findall(r"<li>.*?</li>", html, flags=re.S):
        inp = re.search(r"<input [^>]*>", li).group(0)
        tail = re.search(r'<span class="rk-tail">(.*?)</span></span></label>', li, flags=re.S).group(1)
        out.append((re.search(r'value="([^"]*)"', inp).group(1), re.search(r"<b>(.*?)</b>", li).group(1),
                    re.sub(r"<[^>]+>", "", tail), " checked" in inp, " disabled" in inp))
    return out


NONE_ROW = ("none", "저장소 없음", "중립 작업 폴더", False, False)


def test_목록은_등록_순이고_못_띄우면_잠근다(w):
    html = repo_pick.options(repo_state.judge_all(w), "bb", tails={"aa": "팀 저장소", "nt": "팀 저장소"},
                             none="프로젝트 기본 Alpha 에서 뜬다")
    assert items(html) == [
        ("aa", "Alpha", "~/aa · 팀 저장소", False, False), ("bb", "관제소", "~/bb", True, False),
        ("off", "꺼진것", "꺼짐 · 새 세션과 머지를 받지 않는다", False, True),
        ("nt", "새것", "세션 못 띄움 · 폴더 신뢰가 없다", False, True),
        ("aa-fork", "Alpha-fork", "~/aa-fork", False, False), NONE_ROW, ("", "안 고름", "프로젝트 기본 Alpha 에서 뜬다", False, False)]
    assert 'role="radiogroup"' in html and 'aria-label="저장소"' in html and 'name="key"' in html


def test_새로_만들_때는_안_고름도_미리_고른_것도_없다(w):
    assert ">정하지 않음</b>" in repo_pick.options([], "", none="둘째 줄", none_name="정하지 않음")
    html = repo_pick.options(repo_state.judge_all(w), None, name="repo", box=True)
    assert [g[0] for g in items(html)] == ["aa", "bb", "off", "nt", "aa-fork", "none"] and not any(g[3] for g in items(html))
    assert 'name="repo"' in html and "rk-box" in html


def test_작업_가능이_아니어도_뜨면_고를_수_있다(w):
    j = {**next(j for j in repo_state.judge_all(w) if j["key"] == "bb"), "state": "fix", "word": "머지 막힘",
         "tail": "선언 파일 깨짐 · 세션은 뜬다", "more": 2}
    assert items(repo_pick.options([j], None, tails={"bb": "팀 이슈로 만든다"})) == [
        ("bb", "관제소", "머지 막힘 · 선언 파일 깨짐 · 세션은 뜬다 외 2 · 팀 이슈로 만든다", False, False), NONE_ROW]


def test_이름과_키를_이스케이프한다(w):
    label(w, "bb", "<i>x")
    html = (repo_pick.options(repo_state.judge_all(w), "bb") + repo_pick.launch_line(state(w, issue(w, "repo:bb")))
            + repo_pick.launch_line(state(w, issue(w, "repo:<i>z"))))
    assert "&lt;i&gt;x" in html and "&lt;i&gt;z" in html and "<i>" not in html


def test_이슈의_고르기_폼(w):
    iid, judged = issue(w, "repo:bb"), repo_state.judge_all(w)
    html = repo_pick.form(state(w, iid), judged, "t<k")
    assert f'<form class="rk-form" method="post" action="/issues/{iid}/repo" data-repo-pick>' in html
    assert 'name="token" value="t&lt;k"' in html and re.search(r'<button type="submit"[^>]*>이 저장소로 바꾸기</button>', html)
    assert [g[0] for g in items(html) if g[3]] == ["bb"] and items(html)[-1][:3] == ("", "안 정함", "세션을 띄우기 전에 저장소를 고른다")
    assert [g[0] for g in items(repo_pick.form(state(w, issue(w)), judged, "t")) if g[3]] == [""]
    assert not [g for g in items(repo_pick.form(state(w, issue(w, "repo:ghost")), judged, "t")) if g[3]]


def test_팀_이슈의_고르기_폼은_팀_밖을_까닭과_함께_잠근다(team):
    html = repo_pick.form(state(team, 150), repo_state.judge_all(team), "t")
    assert [(g[0], g[2], g[4]) for g in items(html)] == [
        ("aa", "~/aa · 팀 저장소", False), *((k, repo_pick.TEAM_LOCK, True) for k in ("bb", "off", "nt", "aa-fork", "none")),
        ("", repo_pick.TEAM_LOCK, True)]
    assert not [g for g in items(repo_pick.form(state(team, 50), repo_state.judge_all(team), "t")) if g[4] and g[0] in ("bb", "")]


def test_안_정함은_전체_기본이_아니다(w):
    """「전체 기본」 출처가 없다 — 꼬리표·프로젝트 기본이 없으면 칩·띄우기 줄·고르기 줄이 「안 정함」이다(이슈 #20179 판 2)."""
    assert "default" not in repo_pick._SOURCE and repo_pick._SOURCE["undecided"] == "안 정함"
    st = state(w, issue(w))
    assert (st["source"], st["key"]) == ("undecided", "")
    assert repo_pick.value(st).startswith("안 정함") and "안 고름" not in repo_pick.value(st)
    assert items(repo_pick.form(st, repo_state.judge_all(w), "t"))[-1][:4] == ("", "안 정함", repo_pick.UNDECIDED_LINE, True)
    live = repo_pick.live_lines({**st, "live": {"bg": "x", "repo": None, "path": "~/z"}}, rest=True)
    assert "안 정함" in text(live) and "뜰 저장소가 없다" not in live


def test_기본이_못_띄우면_안_고름이_그렇게_말한다(w, monkeypatch):
    iid = issue(w, "repo:bb")
    in_project(w, iid, "nt")
    last = items(repo_pick.form(state(w, iid), repo_state.judge_all(w), "t"))[-1]
    assert last == ("", "안 고름", "프로젝트 기본 새것 · 세션 못 띄움 · 폴더 신뢰가 없다", False, False)


# ── 띄우기 줄 ─────────────────────────────────────────────────────────

def text(html):
    return re.sub(r"<[^>]+>", "", re.sub(r'<span class="msr".*?</span>', "", html)).strip()


@pytest.mark.parametrize("had,said,why", [
    ("repo:bb", "관제소 폴더에서 뜬다 · ~/bb", ""), ("", "안 정함 · 세션을 띄우기 전에 저장소를 고른다", "세션 못 띄움 · 저장소를 안 정했다"),
    ("repo:nt", "새것으로 정해져 있다 · ~/nt", "세션 못 띄움 · 폴더 신뢰가 없다"),
    ("repo:off", "꺼진것으로 정해져 있다 · ~/off", "꺼짐 · 새 세션과 머지를 받지 않는다"),
    ("repo:ghost", "등록되지 않은 저장소(ghost)로 정해져 있다", "세션 못 띄움 · 등록되지 않은 저장소다")])
def test_띄우기_줄(w, had, said, why):
    st = state(w, issue(w, had))
    html = repo_pick.launch_line(st)
    assert repo_pick.blocked(st) == why
    assert text(html) == said + why and "바꾸기" not in html


def test_작업_가능이_아니면_상태_줄이_더_선다(w):
    st = state(w, issue(w, "repo:bb"))
    st["repo"] = {**st["repo"], "state": "wait", "word": "머지 고치는 중", "tail": "기다리면 된다 · 세션은 뜬다"}
    html = repo_pick.launch_line(st, change='<a href="#irepo">바꾸기</a>')
    assert repo_pick.blocked(st) == "" and ">schedule<" in html
    assert text(html) == "관제소 폴더에서 뜬다 · ~/bb바꾸기머지 고치는 중 · 기다리면 된다 · 세션은 뜬다"


def test_목록_화면은_가벼운_값으로_같은_줄을_그린다(w):
    row = tracker.get(w, issue(w, "repo:nt"))
    st = repo_pick.resolve(w, row, repo_state.judge_all(w))
    assert repo_pick.blocked(st) == "세션 못 띄움 · 폴더 신뢰가 없다"
    assert repo_pick.launch_line(st) == repo_pick.launch_line(state(w, row["id"]))


# ── 길 ────────────────────────────────────────────────────────────────

def post(c, iid, data, accept="application/json"):
    h = http.client.HTTPConnection("127.0.0.1", c.srv.server_address[1], timeout=10)
    h.request("POST", f"/issues/{iid}/repo", urllib.parse.urlencode({"token": TOKEN, **data}),
              {"Content-Type": "application/x-www-form-urlencoded", "Accept": accept})
    r = h.getresponse()
    body = r.read().decode("utf-8")
    h.close()
    return r.status, (json.loads(body) if "json" in r.getheader("Content-Type", "") else body), r.getheader("Location")


def test_길이_바꾸고_되돌린다(w):
    iid = issue(w, "x")
    with LiveConsole() as c:
        said = f"#{iid} 저장소를 관제소로 바꿨다. 새로 띄우는 세션부터다"
        assert post(c, iid, {"key": "bb"})[:2] == (200, {
            "ok": True, "changed": True, "prev": "", "key": "bb", "toast": said, "said": said,
            "undo": {"key": "", "undo": "1", "was": "bb"}})
        assert post(c, iid, {"key": "aa"})[1]["toast"] == f"#{iid} 저장소를 Alpha 로 바꿨다. 새로 띄우는 세션부터다"
        assert post(c, iid, {"key": "bb", "undo": "1"})[1]["toast"] == f"#{iid} 저장소를 관제소로 되돌렸다"
        assert post(c, iid, {"key": "bb"})[1] == {"ok": True, "changed": False, "prev": "bb", "key": "bb", "toast": "", "said": ""}
        assert post(c, iid, {"key": ""})[1]["toast"] == f"#{iid} 저장소를 안 정함으로 되돌렸다"      # 프로젝트 기본도 없다(#20179 판 2)
        in_project(w, base := issue(w, "repo:bb"), "aa")
        assert post(c, base, {"key": ""})[1]["toast"] == f"#{base} 저장소를 안 고름으로 되돌렸다"   # 프로젝트 기본(aa)으로 풀린다
    assert tags(w, iid) == "x"
    rows = w.execute("SELECT src_kind, text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,)).fetchall()
    assert {r["src_kind"] for r in rows} == {"web"}
    assert [r["text"].split(" — ")[1] for r in rows] == [repo_pick.WHERE_ISSUE] * 2 + ["되돌렸다", repo_pick.WHERE_ISSUE]


def test_스크립트가_없으면_그_이슈로_돌아간다(w):
    iid = issue(w)
    with LiveConsole() as c:
        st, _b, loc = post(c, iid, {"key": "bb"}, accept="text/html")
        assert (st, loc, tags(w, iid)) == (302, f"/issues/{iid}", "repo:bb")
        st, b, loc = post(c, iid, {"key": "nt"}, accept="text/html")
        assert (st, loc) == (409, None) and "새것에서 세션을 못 띄운다 — 폴더 신뢰가 없다" in b and f'href="/issues/{iid}"' in b


def test_길의_거절(w):
    iid = issue(w, "repo:aa")
    with LiveConsole() as c:
        got = {k: post(c, iid, d)[:2] for k, d in {
            "ghost": {"key": "ghost"}, "nt": {"key": "nt"}, "none": {}, "token": {"token": "틀림", "key": "bb"}}.items()}
        assert post(c, 99999, {"key": "bb"})[0] == 404
    assert {k: v[0] for k, v in got.items()} == {"ghost": 400, "nt": 409, "none": 400, "token": 403}
    assert all(v[1]["ok"] is False for v in got.values())
    assert got["ghost"][1]["toast"] == "모르는 저장소다: ghost — 아무것도 바꾸지 않았다"
    assert got["nt"][1]["toast"] == "새것에서 세션을 못 띄운다 — 폴더 신뢰가 없다. 아무것도 바꾸지 않았다"
    assert got["none"][1]["toast"] == "어느 저장소 일인지 고른다"
    assert tags(w, iid) == "repo:aa"


def test_길의_규칙_거절은_그_까닭을_그대로_말한다(w):
    iid = issue(w, "repo:aa")
    queued(w, iid)
    assert repo_pick.handle_post(iid, {"key": ["bb"]}) == (409, {
        "ok": False, "toast": f"{MERGE_WAITING}. 아무것도 바꾸지 않았다", "said": f"{MERGE_WAITING}. 아무것도 바꾸지 않았다"})
    assert tags(w, iid) == "repo:aa"


def test_산_세션이_있어도_바꾸고_지금_폴더에서_계속_돈다고_말한다(w, monkeypatch, tmp_path):
    monkeypatch.setattr(sessguard, "proc_start", lambda pid: "100")
    iid = issue(w, "repo:aa")
    tracker.add_session(w, iid, "s", "", SID[:8])
    write_session(sessguard.root(), SID, cwd=str(tmp_path / "aa"))
    live = "산 세션은 지금 폴더에서 계속 돈다 — 다음 회차부터 새 저장소"
    assert repo_pick.handle_post(iid, {"key": ["bb"]})[1]["toast"] == f"#{iid} 저장소를 관제소로 바꿨다. {live}"
    assert repo_pick.handle_post(iid, {"key": ["aa"], "undo": ["1"]})[1]["toast"] == f"#{iid} 저장소를 Alpha 로 되돌렸다. {live}"
    assert repo_pick.handle_post(iid, {"key": ["aa"]})[1]["toast"] == ""                        # 안 바뀌었으면 말할 것이 없다
    assert tags(w, iid) == "repo:aa"


@pytest.mark.parametrize("tag,was", [("repo:aa", "aa"), ("", ""), ("repo:aa", None)])
def test_길의_was_가_지금_키와_같거나_없으면_쓴다(w, tag, was):
    iid = issue(w, tag)
    code, got = repo_pick.handle_post(iid, {"key": ["bb"], **({} if was is None else {"was": [was]})})
    assert (code, got["changed"], tags(w, iid)) == (200, True, "repo:bb")
    assert got["said"] == got["toast"] and got["undo"] == {"key": got["prev"], "undo": "1", "was": "bb"}


@pytest.mark.parametrize("tag,was,key,now", [
    ("repo:aa", "bb", "off", {"vals": {"key": "aa"}, "word": "Alpha", "same": False}),
    ("repo:bb", "aa", "bb", {"vals": {"key": "bb"}, "word": "관제소", "same": True}),
    ("repo:aa", "", "bb", {"vals": {"key": "aa"}, "word": "Alpha", "same": False}),
    ("", "aa", "bb", {"vals": {"key": ""}, "word": "안 정함", "same": False})])
def test_길의_was_가_지금_키와_다르면_안_쓴다(w, tag, was, key, now):
    iid = issue(w, tag)
    code, got = repo_pick.handle_post(iid, {"key": [key], "was": [was]})
    said = f"그새 바뀌었다 — 지금은 저장소 「{now['word']}」이다. 아무것도 바꾸지 않았다."
    assert (code, got) == (409, {"ok": False, "toast": said, "said": said, "now": now})
    assert tags(w, iid) == tag and not picked_logs(w, iid)


@pytest.mark.parametrize("tag", ["repo:aa", ""])
def test_길의_undo_를_되보내면_앞_저장소로_돌아온다(w, tag):
    iid = issue(w, tag)
    undo = repo_pick.handle_post(iid, {"key": ["bb"]})[1]["undo"]
    code, got = repo_pick.handle_post(iid, {k: [v] for k, v in undo.items()})
    assert code == 200 and got["changed"] and "undo" not in got and tags(w, iid) == tag
    assert "undo" not in repo_pick.handle_post(iid, {"key": [undo["key"]]})[1]          # 안 바뀐 저장에도 없다


@pytest.mark.parametrize("tag,key", [("repo:aa", "bb"), ("repo:aa", ""), ("", "bb")])
def test_되돌리기도_그새_바뀐_저장소를_안_덮는다(w, tag, key):
    iid = issue(w, tag)
    undo = repo_pick.handle_post(iid, {"key": [key]})[1]["undo"]
    assert undo["was"] == key
    repo_pick.handle_post(iid, {"key": ["aa-fork"]})
    code, got = repo_pick.handle_post(iid, {k: [v] for k, v in undo.items()})
    assert code == 409 and got["now"] == {"vals": {"key": "aa-fork"}, "word": "Alpha-fork", "same": False} and tags(w, iid) == "repo:aa-fork"


def test_안_정함으로_바꾼_것도_되돌린다(w):
    iid = issue(w, "repo:aa")
    undo = repo_pick.handle_post(iid, {"key": [""]})[1]["undo"]
    code, got = repo_pick.handle_post(iid, {k: [v] for k, v in undo.items()})
    assert code == 200 and got["changed"] and tags(w, iid) == "repo:aa"


def test_세션_등록부를_못_읽어도_바꾼다(w, monkeypatch):
    def broken(*a, **k):
        raise sessguard.RegistryError("깨짐")
    monkeypatch.setattr(sessguard, "registry_rows", broken)
    iid = issue(w, "repo:aa")
    assert repo_pick.handle_post(iid, {"key": ["bb"]})[1]["toast"] == f"#{iid} 저장소를 관제소로 {repo_pick.CHANGED}"


# ── 자산 ──────────────────────────────────────────────────────────────

def test_스타일은_토큰과_정한_크기만_쓴다():
    css = re.sub(r"/\*.*?\*/", "", str(ui.REPOPICK_CSS), flags=re.S)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css)
    assert set(re.findall(r"font-size:(\d+)px", css)) <= {"12", "14", "16", "20"}
    assert set(re.findall(r"font-weight:(\d+)", css)) <= {"400", "600"}
    sizes = [int(n) for v in re.findall(r"(?:padding|margin|gap)[\w-]*:([^;}]+)", css) for n in re.findall(r"(\d+)px", v)]
    assert sizes and not [n for n in sizes if n % 4]


def test_아이콘은_가진_것만_쓴다():
    icons = {i for i, _c in repo_pick.MARK.values()}
    assert icons <= icon_scan.manifest_names() and icons <= set(icon_scan.scan_sources())


# ── 「저장소 없음」 줄 · 머지 잠금 · 어긋남 줄(이슈 #20179 판 5 작업 6) ─────────────────

def test_저장소_없음_줄은_등록_저장소_뒤_안_정함_앞에_선다(w):
    judged = repo_state.judge_all(w)
    assert [g[0] for g in items(repo_pick.form(state(w, issue(w, "repo:bb")), judged, "t"))] == [
        "aa", "bb", "off", "nt", "aa-fork", "none", ""]
    assert items(repo_pick.options([], None, name="repo"))[-1] == NONE_ROW         # 새로 만드는 자리에도, 등록이 없어도
    assert "none" not in [g[0] for g in items(repo_pick.options(judged, "", no_repo=False))]


def test_저장소_없음으로_정한_이슈는_그_줄이_골라지고_뜰_수_있다(w, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "NEUTRAL_DIR", str(tmp_path / "neutral"))
    (tmp_path / ".claude.json").write_text(json.dumps({"projects": {str(tmp_path / "neutral"): {"hasTrustDialogAccepted": True}}}),
                                          encoding="utf-8")
    st = state(w, issue(w, "repo:none"))
    assert [g[0] for g in items(repo_pick.form(st, repo_state.judge_all(w), "t")) if g[3]] == ["none"]
    assert repo_pick.blocked(st) == "" and "저장소 없음" in repo_pick.value(st)
    assert text(repo_pick.launch_line(st)) == "저장소 없음 폴더에서 뜬다 · ~/neutral"
    assert "등록되지 않은" not in repo_pick.origin_text(st)
    light = repo_pick.resolve(w, tracker.get(w, st["iid"]), repo_state.judge_all(w))
    assert repo_pick.blocked(light) == "" and repo_pick.launch_line(light) == repo_pick.launch_line(st)


def test_저장소_없음의_중립_폴더를_못_쓰면_못_띄운다고_말한다(w, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "NEUTRAL_DIR", str(tmp_path / "neutral"))               # 폴더 신뢰가 없다
    st = state(w, issue(w, "repo:none"))
    assert repo_pick.blocked(st) == "세션 못 띄움 · 폴더 신뢰가 없다"


def merge_note(html):
    m = re.search(r'<p class="rk-tail rk-merge">(.*?)</p>', html)
    return m and m.group(1)


@pytest.mark.parametrize("state_", tracker.MERGE_OPEN_STATES)
def test_머지_요청이_줄에_서_있으면_고르기_전에_모든_줄을_잠근다(w, state_):
    iid = issue(w, "repo:bb")
    html = repo_pick.form(state(w, iid), repo_state.judge_all(w), "t")
    assert merge_note(html) is None and not any(g[4] for g in items(html) if g[0] in ("aa", "none", ""))
    queued(w, iid, state_)
    st = state(w, iid)
    html = repo_pick.form(st, repo_state.judge_all(w), "t")
    assert st["merge"] == "Alpha"
    assert merge_note(html) == "머지 요청이 Alpha 줄에 있다 — 끝나거나 빼고 바꾼다"
    assert [g[0] for g in items(html) if not g[4]] == []                                  # 고른 줄(bb)도 잠근다
    assert {g[2] for g in items(html)} == {repo_pick.MERGE_LOCK}
    assert re.search(r'<button type="submit"[^>]*disabled', html)


def test_머지_잠금은_남의_이슈나_줄을_떠난_요청에는_없다(w):
    iid = issue(w, "repo:bb")
    queued(w, iid, "merged")
    queued(w, issue(w, "repo:aa"))
    assert state(w, iid)["merge"] == "" and merge_note(repo_pick.form(state(w, iid), repo_state.judge_all(w), "t")) is None


def test_머지_요청의_줄_칸이_비면_이름_없이_줄이라고만_말한다(w):
    """옛 행의 빈 `repo` 칸은 기본 저장소 줄이지만 이슈 판정은 기본 저장소를 읽지 않는다 — 이름을 안 댄다."""
    iid = issue(w, "repo:bb")
    w.execute("INSERT INTO merge_request(issue_id, repo, branch, state, created, updated) VALUES(?,?,?,?,?,?)",
              (iid, "", "wt-x", "waiting", "t", "t"))
    w.commit()
    st = state(w, iid)
    assert st["merge"] == "줄" and merge_note(repo_pick.form(st, repo_state.judge_all(w), "t")) == "머지 요청이 줄에 있다 — 끝나거나 빼고 바꾼다"


def test_팀_잠금과_머지_잠금이_겹치면_머지가_이긴다(team):
    queued(team, 150)
    html = repo_pick.form(state(team, 150), repo_state.judge_all(team), "t")
    assert {g[2] for g in items(html)} == {repo_pick.MERGE_LOCK}


def titled(conn, title, tags):
    iid = tracker.create(conn, title, size="S", tags=tags)
    assert iid
    return iid


def mismatch_part(html):
    m = re.search(r'<div class="rk-mismatch">.*?</div>', html, flags=re.S)
    return m and m.group(0)


def test_제목이_다른_저장소를_말하면_어긋남_줄과_맞다_단추가_선다(w):
    iid = titled(w, "관제소 화면 고치기", "repo:aa")
    html = repo_pick.form(state(w, iid), repo_state.judge_all(w), "t<k")
    part = mismatch_part(html)
    assert text(part) == "제목은 관제소 — 꼬리표가 정본이다맞다"
    assert f'action="/issues/{iid}/repo"' in part and 'name="confirm" value="1"' in part and 'name="token" value="t&lt;k"' in part
    assert "data-repo-pick" in part and "data-repo-confirm" in part
    assert html.count("<form") == 2 and html.index("</form>") < html.index("rk-mismatch")      # 폼 안에 폼을 두지 않는다


def test_어긋남_줄은_어긋나지_않으면_없다(w):
    judged = repo_state.judge_all(w)
    for title, tags in (("그냥 일", "repo:aa"), ("Alpha 일", "repo:aa"), ("Alpha 와 관제소 일", "repo:aa"), ("관제소 일", ""),
                        ("관제소 일", "repo:bb")):
        assert mismatch_part(repo_pick.form(state(w, titled(w, title, tags)), judged, "t")) is None, (title, tags)


def test_맞다로_닫으면_줄이_사라지고_꼬리표가_바뀌면_다시_선다(w):
    iid = titled(w, "관제소 화면 고치기", "repo:aa")
    assert repo_pick.handle_post(iid, {"token": ["T"], "confirm": ["1"]}) == (200, {
        "ok": True, "toast": "제목은 다르지만 꼬리표 Alpha 가 맞다고 적었다", "said": "제목은 다르지만 꼬리표 Alpha 가 맞다고 적었다",
        "confirmed": True, "changed": False, "key": "aa", "prev": "aa"})
    assert tags(w, iid) == "repo:aa"
    assert [r["text"] for r in tracker.logs(w, iid) if r["text"].startswith(repo_suggest.CONFIRM_PREFIX)] == ["[저장소 확인] aa 맞다"]
    judged = repo_state.judge_all(w)
    assert mismatch_part(repo_pick.form(state(w, iid), judged, "t")) is None
    assert repo_pick.handle_post(iid, {"confirm": ["1"]})[1]["toast"] == ""                # 두 번째는 쓸 것이 없다
    assert len([r for r in tracker.logs(w, iid) if r["text"].startswith(repo_suggest.CONFIRM_PREFIX)]) == 1
    repos.pick(w, iid, "aa-fork", where="가")                                              # 꼬리표가 바뀌면 옛 맞다는 가리지 못한다
    assert mismatch_part(repo_pick.form(state(w, iid), judged, "t"))


def test_맞다의_거절(w):
    assert repo_pick.handle_post(99999, {"confirm": ["1"]})[0] == 404
    iid = titled(w, "관제소 일", "")
    code, got = repo_pick.handle_post(iid, {"confirm": ["1"]})
    assert (code, got["ok"]) == (400, False) and not tracker.logs(w, iid)


def test_맞다는_길에서_토큰을_받고_json을_낸다(w):
    iid = titled(w, "관제소 화면 고치기", "repo:aa")
    with LiveConsole() as c:
        assert post(c, iid, {"confirm": "1", "token": "틀림"})[0] == 403
        st, body, _ = post(c, iid, {"confirm": "1"})
        assert (st, body["ok"], body["confirmed"]) == (200, True, True)
        st, _b, loc = post(c, iid, {"confirm": "1"}, accept="text/html")
        assert (st, loc) == (302, f"/issues/{iid}")


def test_프로젝트_기본은_저장소_없음_줄이_없다(w):
    import repos_steps
    conn_project = {"key": "pj", "name": "프로젝트", "default_repo": ""}
    assert "none" not in [g[0] for g in items(repos_steps.project_html("t", conn_project, repo_state.judge_all(w)))]
