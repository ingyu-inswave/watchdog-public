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
    """저장소 다섯 — `aa`(이름 「Alpha」, 전체 기본), `bb`(「관제소」), `off`(꺼짐), `nt`(신뢰 없음), `aa-fork`(폴더 이름이 `aa` 로 시작)."""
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
    assert picked_logs(w, iid) == ["[저장소] 관제소 → 안 고름(Alpha) — 나", "[저장소] 안 고름(Alpha) → 관제소 — 가"]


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


def test_다른_실행기의_신뢰는_여기서_안_잰다(w):
    repos.bind(w, "nt", "other", "/no/such/remote")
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
        ("bb", "bb", "issue"), ("bb", "", "project"), ("aa", "", "default"), ("ghost", "ghost", "issue")]
    assert sts[0]["repo"]["name"] == "관제소" and sts[3]["repo"] is None
    assert [repo_pick.origin_text(s) for s in sts] == [
        "이 이슈에서 고른 값이다.", "고른 적이 없어 프로젝트 기본 관제소에서 뜬다.", "고른 적이 없어 전체 기본 Alpha 에서 뜬다.",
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


def test_화면_요청이_아니면_전체_기본_그대로다(w, monkeypatch):
    """같은 프로젝트의 다른 이슈, 프로젝트에 안 묶인 화면 요청, 관제소 저장소를 등록하지 않은 콘솔은 전과 같다."""
    monkeypatch.setattr(config, "SELF_REPO", ("bb", ""))
    ids = [sent(w, src=("web", "새 이슈 판")), sent(w, project=False)]
    assert [(state(w, i)["key"], state(w, i)["source"]) for i in ids] == [("aa", "default")] * 2 and repos.unpicked_open(w) == 2
    monkeypatch.setattr(config, "SELF_REPO", ("", ""))
    iid = sent(w)
    assert (state(w, iid)["key"], state(w, iid)["source"]) == ("aa", "default") and repos.unpicked_open(w) == 3


def test_기본이_못_띄우거나_없으면_뜬다고_하지_않는다(w, monkeypatch):
    iid = issue(w)
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "nt")
    assert repo_pick.origin_text(state(w, iid)) == "고른 적이 없어 전체 기본 새것으로 정해져 있다."
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "")
    st = state(w, iid)
    assert (st["key"], st["repo"]) == ("", None) and repo_pick.origin_text(st) == "고른 적이 없고 전체 기본 저장소가 없다."
    assert repo_pick.blocked(st) == "세션 못 띄움 · 전체 기본 저장소가 없다"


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
    repos.pick(team, 150, "bb", where="가")
    got = [tuple(r) for r in team.execute("SELECT * FROM sync_outbox")]
    assert any("tags" in str(r) for r in got), got


def test_개인_이슈가_팀_조건을_얻으면_로그가_선다(team):
    iid = issue(team, "repo:bb")
    repos.pick(team, iid, "aa", where="가")
    assert teamsync.GAINED_LOG in [r["text"] for r in tracker.logs(team, iid)]


def test_팀_글(team):
    origin = {i: repo_pick.origin_text(state(team, i)) for i in (50, 51, 150)}
    assert origin[150] == "이 이슈에서 고른 값이다. 팀 이슈라 바꾼 값이 팀 서버로도 간다. 개인 저장소를 골라도 팀 이슈로 남는다."
    assert origin[50] == ("이 이슈에서 고른 값이다. 개인 저장소로 바꾸면 이 이슈의 「팀으로 올리기」가 사라진다."
                          " 팀 서버로 가는 것은 없다.")
    assert origin[51] == "이 이슈에서 고른 값이다."                          # 부모가 팀 번호라 조건이 안 사라진다
    repos.pick(team, 50, "bb", where="가")
    assert repo_pick.origin_text(state(team, 50)) == "이 이슈에서 고른 값이다."


def test_팀_꼬리는_자리마다_다르다(team):
    assert state(team, 50)["tails"] == {"aa": "팀 저장소"}                    # 전환 전 번호는 머지도 된다
    mine = issue(team, "x")
    assert mine > 20000 and state(team, mine)["tails"] == {"aa": "팀 저장소 · 머지하려면 팀으로 올린다"}
    assert state(team, 150)["tails"] == {"aa": "팀 저장소", **{k: "다른 팀원 콘솔에는 없다" for k in ("bb", "off", "nt", "aa-fork")}}
    assert repo_pick.team_tails(team, repo_state.judge_all(team)) == {"aa": "팀 이슈로 만든다"}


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


def test_목록은_등록_순이고_못_띄우면_잠근다(w):
    html = repo_pick.options(repo_state.judge_all(w), "bb", tails={"aa": "팀 저장소", "nt": "팀 저장소"},
                             none="전체 기본 Alpha 에서 뜬다")
    assert items(html) == [
        ("aa", "Alpha", "~/aa · 팀 저장소", False, False), ("bb", "관제소", "~/bb", True, False),
        ("off", "꺼진것", "꺼짐 · 새 세션과 머지를 받지 않는다", False, True),
        ("nt", "새것", "세션 못 띄움 · 폴더 신뢰가 없다", False, True),
        ("aa-fork", "Alpha-fork", "~/aa-fork", False, False), ("", "안 고름", "전체 기본 Alpha 에서 뜬다", False, False)]
    assert 'role="radiogroup"' in html and 'aria-label="저장소"' in html and 'name="key"' in html


def test_새로_만들_때는_안_고름도_미리_고른_것도_없다(w):
    assert ">정하지 않음</b>" in repo_pick.options([], "", none="둘째 줄", none_name="정하지 않음")
    html = repo_pick.options(repo_state.judge_all(w), None, name="repo", box=True)
    assert [g[0] for g in items(html)] == ["aa", "bb", "off", "nt", "aa-fork"] and not any(g[3] for g in items(html))
    assert 'name="repo"' in html and "rk-box" in html


def test_작업_가능이_아니어도_뜨면_고를_수_있다(w):
    j = {**next(j for j in repo_state.judge_all(w) if j["key"] == "bb"), "state": "fix", "word": "머지 막힘",
         "tail": "선언 파일 깨짐 · 세션은 뜬다", "more": 2}
    assert items(repo_pick.options([j], None, tails={"bb": "팀 이슈로 만든다"})) == [
        ("bb", "관제소", "머지 막힘 · 선언 파일 깨짐 · 세션은 뜬다 외 2 · 팀 이슈로 만든다", False, False)]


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
    assert [g[0] for g in items(html) if g[3]] == ["bb"] and items(html)[-1][:3] == ("", "안 고름", "전체 기본 Alpha 에서 뜬다")
    assert [g[0] for g in items(repo_pick.form(state(w, issue(w)), judged, "t")) if g[3]] == [""]
    assert not [g for g in items(repo_pick.form(state(w, issue(w, "repo:ghost")), judged, "t")) if g[3]]


def test_기본이_못_띄우면_안_고름이_그렇게_말한다(w, monkeypatch):
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "nt")
    last = items(repo_pick.form(state(w, issue(w, "repo:bb")), repo_state.judge_all(w), "t"))[-1]
    assert last == ("", "안 고름", "전체 기본 새것 · 세션 못 띄움 · 폴더 신뢰가 없다", False, False)


# ── 띄우기 줄 ─────────────────────────────────────────────────────────

def text(html):
    return re.sub(r"<[^>]+>", "", re.sub(r'<span class="msr".*?</span>', "", html)).strip()


@pytest.mark.parametrize("had,said,why", [
    ("repo:bb", "관제소 폴더에서 뜬다 · ~/bb", ""), ("", "안 고름 · Alpha 폴더에서 뜬다 · ~/aa", ""),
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
        assert post(c, iid, {"key": "bb"})[:2] == (200, {
            "ok": True, "changed": True, "prev": "", "key": "bb", "toast": f"#{iid} 저장소를 관제소로 바꿨다. 새로 띄우는 세션부터다"})
        assert post(c, iid, {"key": "aa"})[1]["toast"] == f"#{iid} 저장소를 Alpha 로 바꿨다. 새로 띄우는 세션부터다"
        assert post(c, iid, {"key": "bb", "undo": "1"})[1]["toast"] == f"#{iid} 저장소를 관제소로 되돌렸다"
        assert post(c, iid, {"key": "bb"})[1] == {"ok": True, "changed": False, "prev": "bb", "key": "bb", "toast": ""}
        assert post(c, iid, {"key": ""})[1]["toast"] == f"#{iid} 저장소를 안 고름으로 되돌렸다"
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
