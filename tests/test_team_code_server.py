"""팀 모드 code-server(이슈 #1246) — 맥박 워크트리 목록, 사람별 `code.server_url`, 보는 사람 것만 여는 `/o/`.

설치 7단계(`bin/executor install`)는 `test_executor_install.py` 가 잰다. 여기는 그 뒤 길이다.
① 실행기가 맥박에 `worktrees`·`code_server_url` 을 싣는다(`executor_beat.collect`, `codeopen.worktree_rows`).
② 콘솔이 실행기별로 목록을 덮어 저장하고, 사람 설정이 비었을 때만 주소를 채운다(`executor_api.beat`).
③ 팀 모드 `/o/<슬러그>`·`/o`·「code-server」 바로가기는 보는 사람의 실행기 목록과 그 사람 주소로만 연다.
④ 개인 모드는 그대로다(콘솔 장비 git·`CODE_SERVER_BASE`).

팀 콘솔은 진짜 소켓(`LiveConsole`)으로 찌르고, 밖으로 나가는 길(자식 프로세스·남의 소켓)은 막는다."""
import json
import os
import socket
import subprocess
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import codeopen
import codepick
import codeview
import config
import console
import defaults
import executor
import executor_api
import executor_beat
import gitlog
import links
import people
import sesstoken
import tracker
from helpers import LiveConsole

TOKEN = "team-code-server-token"
MIA_URL = "http://127.0.0.1:8443"


# ── ① 실행기: 맥박에 싣는 목록 ──────────────────────────────────────────────

def _git(*args, cwd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
                    *args], cwd=cwd, check=True, capture_output=True)


def _repo(tmp_path, name, worktrees):
    repo = tmp_path / name
    repo.mkdir()
    _git("init", "-q", "-b", "main", cwd=repo)
    (repo / "f").write_text("x")
    _git("add", "f", cwd=repo)
    _git("commit", "-q", "-m", "init", cwd=repo)
    for w in worktrees:
        _git("worktree", "add", "-q", "-b", "br-" + w.replace(" ", "-"), str(repo / ".worktrees" / w), cwd=repo)
    return repo


def test_worktree_rows_follow_codeopen_rules(tmp_path):
    """`codeopen.worktree_map` 과 같은 규칙 — 없어진 디렉터리·규약 밖 이름은 빠진다. 줄은 슬러그·경로·저장소 키·브랜치."""
    repo = _repo(tmp_path, "r", ["alive", "gone", "bad name"])
    import shutil
    shutil.rmtree(repo / ".worktrees" / "gone")
    rows = codeopen.worktree_rows({"proj": str(repo), "missing": str(tmp_path / "nope")})
    got = {r["slug"]: r for r in rows}
    assert set(got) == {"r", "alive"}
    assert got["alive"] == {"slug": "alive", "path": str(repo / ".worktrees" / "alive"), "repo": "proj",
                            "branch": "br-alive", "main": False}
    assert got["r"]["branch"] == "main" and got["r"]["path"] == str(repo) and got["r"]["main"] is True
    # 같은 체크아웃을 두 키로 묶어도 한 번만 싣는다
    assert len(codeopen.worktree_rows({"a": str(repo), "b": str(repo)})) == 2
    # `worktree_map` 도 같은 파서를 지난다(개인 모드 회귀)
    assert codeopen.worktree_map([str(repo)]) == {"r": [str(repo)], "alive": [str(repo / ".worktrees" / "alive")]}


def test_beat_carries_worktrees_and_code_url():
    rows = [{"slug": f"w{i}", "path": f"/h/w{i}", "repo": "r", "branch": f"b{i}"} for i in range(3)]
    body = executor_beat.collect({}, {}, [], worktree_rows=rows, code_url=MIA_URL)["beat"]
    assert body["worktrees"] == rows and body["code_server_url"] == MIA_URL
    # 없으면 칸을 싣지 않는다 — 콘솔이 앞 목록·사람 설정을 둔다
    body = executor_beat.collect({}, {}, [])["beat"]
    assert "worktrees" not in body and "code_server_url" not in body
    # 빈 목록은 싣는다(「워크트리 없음」)
    assert executor_beat.collect({}, {}, [], worktree_rows=[])["beat"]["worktrees"] == []


def test_beat_worktrees_capped_at_300():
    rows = [{"slug": f"w{i}", "path": f"/h/w{i}", "repo": "r", "branch": ""} for i in range(450)]
    body = executor_beat.collect({}, {}, [], worktree_rows=rows)["beat"]
    assert len(body["worktrees"]) == executor_beat.WORKTREES_MAX == 300


def test_beat_worktrees_trims_journal_not_worktrees():
    """크기 상한에서는 장부를 덜어 내지, 워크트리 칸을 덜어 내지 않는다(상한 300 이 몫을 정한다)."""
    rows = [{"slug": f"w{i}", "path": "/h/" + "x" * 200, "repo": "r", "branch": ""} for i in range(300)]
    journal = [{"work": i, "state": "done", "result": {"x": "y" * 100}} for i in range(50)]
    base = len(executor_beat.wire(executor_beat.collect({}, {}, [], worktree_rows=rows)["beat"]))
    out = executor_beat.collect({}, {}, list(journal), worktree_rows=rows, limit=base + 1000)["beat"]
    assert len(out["worktrees"]) == 300 and 0 < len(out["journal"]) < 50


def test_worktrees_memo(tmp_path, monkeypatch):
    """목록은 `WORKTREES_EVERY_SEC` 에 한 번만 다시 잰다 — 저장소마다 git 이 뜨므로 맥박마다 치지 않는다."""
    monkeypatch.setattr(executor_beat, "_WT_MEMO", {})
    calls = []
    monkeypatch.setattr(codeopen, "worktree_rows", lambda repos: calls.append(repos) or [{"slug": "a"}])
    assert executor_beat.worktrees({"r": "/x"}, now=100.0) == [{"slug": "a"}]
    assert executor_beat.worktrees({"r": "/x"}, now=130.0) == [{"slug": "a"}]
    assert len(calls) == 1
    executor_beat.worktrees({"r": "/x"}, now=100.0 + executor_beat.WORKTREES_EVERY_SEC)
    assert len(calls) == 2
    assert executor_beat.worktrees({}) == [] and executor_beat.worktrees(None) == []


def test_daemon_reads_repos_and_code_url_each_beat(tmp_path, monkeypatch):
    """데몬은 맥박마다 실행기 설정을 다시 읽는다 — 뜬 뒤에 `executor repo` 가 더한 저장소와 설치 7단계가 적은 주소가
    다시 띄우지 않아도 실린다. 파일이 없으면 뜰 때 읽은 값."""
    conf_path = tmp_path / "executor.toml"
    monkeypatch.setattr(config, "EXECUTOR_CONF_PATH", str(conf_path))
    monkeypatch.setattr(executor, "JOURNAL", str(tmp_path / "ex" / "journal.jsonl"))
    seen = []
    monkeypatch.setattr(executor_beat, "worktrees", lambda repos, **kw: seen.append(repos) or [])

    class _C:
        def beat(self, body):
            return {}
    start = {"console": "http://x", "token": "wde_x", "repos": {"a": "/a"}, "max_sessions": 1}
    d = executor.Daemon(start, client=_C())
    body = d.beat_body()
    assert seen[-1] == {"a": "/a"} and "code_server_url" not in body
    conf_path.write_text('console = "http://x"\ntoken = "wde_x"\n[repos]\na = "/a"\nb = "/b"\n'
                         '[code]\nserver_url = "http://127.0.0.1:8443"\n')
    body = d.beat_body()
    assert seen[-1] == {"a": "/a", "b": "/b"} and body["code_server_url"] == "http://127.0.0.1:8443"
    conf_path.write_text("깨진 = [")
    d.beat_body()
    assert seen[-1] == {"a": "/a"}


# ── ② 콘솔: 맥박 받기 ───────────────────────────────────────────────────────

@pytest.fixture
def team_db(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "service-token"))
    monkeypatch.setattr(codeopen, "_TEAM_MEMO", {})
    monkeypatch.setattr(codeopen, "TEAM_MEMO_SEC", 0)
    c = tracker.connect()
    w = {}
    try:
        for login in ("mia", "bob"):
            uid = people.add(c, login, role="member")
            eid = people.executor_new(c, uid, f"{login}-pc")[0]
            cookie, csrf = auth.login_start(c, uid, ip="127.0.0.1", ua="t")
            w[login] = {"uid": uid, "ex": eid, "cookie": {"Cookie": f"{auth.COOKIE}={cookie}"}, "csrf": csrf}
    finally:
        c.close()
    yield w
    auth.clear()


def _wt(eid):
    c = tracker.connect()
    try:
        row = c.execute("SELECT worktrees, worktrees_at, last_beat FROM executor WHERE id=?", (eid,)).fetchone()
        return json.loads(row["worktrees"]), row["worktrees_at"], row["last_beat"]
    finally:
        c.close()


def _pref(uid):
    c = tracker.connect()
    try:
        return people.pref_get(c, "code.server_url", uid, "")
    finally:
        c.close()


MIA_ROWS = [{"slug": "i9-feat", "path": "/srv/mia/git/E/.worktrees/i9-feat", "repo": "edge", "branch": "i9-feat",
             "main": False},
            {"slug": "E", "path": "/srv/mia/git/E", "repo": "edge", "branch": "develop", "main": True}]


def test_beat_stores_worktrees_last_wins(team_db):
    ex = team_db["mia"]["ex"]
    executor_api.beat(ex, {"worktrees": MIA_ROWS})
    rows, at, last = _wt(ex)
    assert rows == MIA_ROWS and at == last != ""
    executor_api.beat(ex, {"worktrees": MIA_ROWS[:1]})
    assert _wt(ex)[0] == MIA_ROWS[:1]
    # 옛 실행기(칸 없음)는 목록을 건드리지 않는다
    executor_api.beat(ex, {"journal": []})
    assert _wt(ex)[0] == MIA_ROWS[:1]
    # 빈 목록은 덮는다
    executor_api.beat(ex, {"worktrees": []})
    assert _wt(ex)[0] == []
    # 남의 실행기 목록은 그대로
    assert _wt(team_db["bob"]["ex"])[0] == []


def test_beat_drops_bad_rows_and_caps(team_db):
    ex = team_db["mia"]["ex"]
    bad = [{"slug": "../x", "path": "/a"}, {"slug": "ok", "path": "relative"}, {"slug": "nl", "path": "/a\nb"},
           {"slug": "ok2", "path": "/a/ok2", "repo": 3, "branch": None, "extra": "버린다"}]
    executor_api.beat(ex, {"worktrees": bad})
    assert _wt(ex)[0] == [{"slug": "ok2", "path": "/a/ok2", "repo": "", "branch": "", "main": False}]
    many = [{"slug": f"w{i}", "path": f"/a/w{i}"} for i in range(400)]
    executor_api.beat(ex, {"worktrees": many})
    assert len(_wt(ex)[0]) == executor_api.WORKTREES_MAX
    with pytest.raises(executor_api.ApiError):
        executor_api.beat(ex, {"worktrees": "x"})


def _ex_url(eid):
    c = tracker.connect()
    try:
        return c.execute("SELECT code_server_url FROM executor WHERE id=?", (eid,)).fetchone()[0]
    finally:
        c.close()


def test_beat_stores_executor_code_url(team_db):
    """맥박의 주소는 그 실행기 행에 덮어쓴다 — 다시 설치해 바뀌면 따라간다. 칸이 없거나 꼴 밖이면 그대로. 사람 설정은
    건드리지 않는다(사람이 손으로 적는 덮어쓰기다)."""
    mia = team_db["mia"]
    executor_api.beat(mia["ex"], {"code_server_url": MIA_URL})
    assert _ex_url(mia["ex"]) == MIA_URL
    executor_api.beat(mia["ex"], {"code_server_url": "https://192.0.2.5:9443"})
    assert _ex_url(mia["ex"]) == "https://192.0.2.5:9443"
    executor_api.beat(mia["ex"], {"journal": []})
    executor_api.beat(mia["ex"], {"code_server_url": "javascript:alert(1)"})
    assert _ex_url(mia["ex"]) == "https://192.0.2.5:9443"
    assert _pref(mia["uid"]) == ""
    assert _ex_url(team_db["bob"]["ex"]) == ""


def test_clean_row_caps_repo_and_branch():
    row = codeopen._clean_row({"slug": "a", "path": "/a", "repo": "r" * 65, "branch": "b" * 256, "main": 1})
    assert row == {"slug": "a", "path": "/a", "repo": "", "branch": "", "main": False}
    row = codeopen._clean_row({"slug": "a", "path": "/a", "repo": "r" * 64, "branch": "b" * 255, "main": True})
    assert len(row["repo"]) == 64 and len(row["branch"]) == 255 and row["main"] is True


# ── ③ 팀 모드 열기 ──────────────────────────────────────────────────────────

@pytest.fixture
def team(monkeypatch, team_db):
    def _no_proc(*a, **kw):
        raise OSError("team code-server: 자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    # 팀 모드는 콘솔 장비의 git 을 보지 않는다 — 부르면 선다
    monkeypatch.setattr(codeopen, "worktree_map", lambda *a, **k: pytest.fail("팀 모드가 콘솔 git 을 봤다"))
    monkeypatch.setattr(config, "CODE_SERVER_BASE", "https://console-wide.example:8443")   # 팀 모드는 안 본다
    executor_api.beat(team_db["mia"]["ex"], {"worktrees": MIA_ROWS, "code_server_url": MIA_URL})
    executor_api.beat(team_db["bob"]["ex"],
                      {"worktrees": [{"slug": "bob-wt", "path": "/srv/bob/wt", "repo": "edge", "branch": "x"}]})
    lc = LiveConsole()
    port = lc.srv.server_address[1]
    real = socket.create_connection

    def _only_self(address, *a, **kw):
        if address[0] in ("127.0.0.1", "localhost") and address[1] == port:
            return real(address, *a, **kw)
        raise OSError(f"team code-server: 외부 연결 금지 {address}")
    monkeypatch.setattr(socket, "create_connection", _only_self)
    with lc:
        team_db["lc"] = lc
        yield team_db


def _get(w, who, path):
    status, h, body = w["lc"].request("GET", path, dict(w[who]["cookie"]))
    return status, h.get("location", ""), body


def test_team_open_own_worktree_redirects(team):
    code, loc, _ = _get(team, "mia", "/o/i9-feat")
    assert code == 302
    assert loc == MIA_URL + "/?folder=" + urllib.parse.quote("/srv/mia/git/E/.worktrees/i9-feat", safe="")
    code, loc, _ = _get(team, "mia", "/o/i9")                        # 접두 유일도 같은 규칙
    assert code == 302 and loc.endswith(urllib.parse.quote("/.worktrees/i9-feat", safe=""))


def test_team_open_others_worktree_404(team):
    """남의 워크트리는 내 목록에 없다 — 열지 않는다(그 사람 PC 에 있어 내 code-server 로는 못 연다)."""
    code, loc, body = _get(team, "mia", "/o/bob-wt")
    assert code == 404 and loc == "" and "bob-wt" in body
    assert "/srv/bob" not in body


def test_team_open_without_server_url_404(team):
    """bob 은 주소가 없다(맥박이 안 실었다) — 자기 워크트리여도 404 이고 고치는 길을 말한다."""
    code, loc, body = _get(team, "bob", "/o/bob-wt")
    assert code == 404 and loc == ""
    assert "code-server 주소가 없다" in body and "code.server_url" in body


def test_team_open_ambiguous_refuses(team):
    executor_api.beat(team["mia"]["ex"], {"worktrees": MIA_ROWS + [
        {"slug": "i9-feat", "path": "/srv/mia/git/C/.worktrees/i9-feat", "repo": "claude", "branch": "i9-feat"}]})
    code, loc, body = _get(team, "mia", "/o/i9-feat")
    assert code == 404 and loc == "" and "모호" in body


def test_team_open_revoked_executor_not_used(team):
    c = tracker.connect()
    try:
        people.executor_revoke(c, team["mia"]["ex"], by=team["mia"]["uid"])
    finally:
        c.close()
    assert _get(team, "mia", "/o/i9-feat")[0] == 404


def test_team_picker_lists_only_own(team):
    code, _loc, body = _get(team, "mia", "/o")
    assert code == 200
    assert "i9-feat" in body and "bob-wt" not in body
    assert MIA_URL + "/?folder=" in body
    code, _loc, body = _get(team, "bob", "/o")
    assert code == 200 and "code-server 주소가 없다" in body


def test_team_picker_sorted_by_name():
    """본체 체크아웃(★) → 브랜치 → 「기타」 안에서 이름순. 주소 없는 줄은 열 곳이 없어 빠진다. 줄마다 제 실행기 주소."""
    rows = [{"slug": s_, "path": f"/h/{s_}", "repo": "r", "branch": b_, "main": m, "base": base}
            for s_, b_, m, base in (("zeta", "z", False, MIA_URL), ("alpha", "a", False, "https://192.0.2.5:9443"),
                                    ("det", "", False, MIA_URL), ("root", "main", True, MIA_URL),
                                    ("nourl", "n", False, ""))]
    ((label, got),) = codepick.team_tabs(rows)
    assert label == "r" and [x["slug"] for x in got] == ["root", "alpha", "zeta", "det"]
    assert got[0]["kind"] == "main"
    assert got[1]["url"] == "https://192.0.2.5:9443/?folder=%2Fh%2Falpha"
    assert got[2]["url"] == MIA_URL + "/?folder=%2Fh%2Fzeta"


def test_team_edit_link_only_for_viewer(team, monkeypatch):
    """「code-server」 바로가기는 보는 사람의 실행기 목록에 그 (저장소, 브랜치) 워크트리가 하나 있을 때만 — 남의 것과
    주소 없는 사람에겐 없다. 관전(콘솔 장비 워크트리)은 따로 판단한다."""
    monkeypatch.setitem(config.MERGE_REPOS, "edge", {"path": "/srv/edge", "base": "develop", "label": "edge"})

    def entries(who):
        auth.bind(auth.Principal(team[who]["uid"], "member", "cookie", csrf="c"))
        try:
            return links.branch_entries("edge", "i9-feat", "develop", branch_map={}, worktrees={})
        finally:
            auth.clear()
    got = entries("mia")
    assert (links.EDIT_LABEL, "/o/i9-feat", links.ICON[links.EDIT_LABEL]) in got
    assert links.EDIT_LABEL not in [e[0] for e in entries("bob")]          # 주소도 없고 그 워크트리도 남의 것
    c = tracker.connect()
    try:
        people.pref_set(c, "code.server_url", team["bob"]["uid"], "http://127.0.0.1:9000")
    finally:
        c.close()
    assert links.EDIT_LABEL not in [e[0] for e in entries("bob")]          # 주소가 있어도 남의 워크트리엔 없다
    monkeypatch.setitem(config.MERGE_REPOS, "other", {"path": "/srv/o", "base": "develop", "label": "o"})
    auth.bind(auth.Principal(team["mia"]["uid"], "member", "cookie", csrf="c"))
    try:
        assert links.EDIT_LABEL not in [e[0] for e in links.branch_entries("other", "i9-feat", "develop",
                                                                           branch_map={}, worktrees={})]
    finally:
        auth.clear()


def _second_executor(w, who, name, url, rows, now=None):
    c = tracker.connect()
    try:
        eid = people.executor_new(c, w[who]["uid"], name)[0]
    finally:
        c.close()
    executor_api.beat(eid, {"worktrees": rows, "code_server_url": url}, now=now)
    return eid


LAPTOP_URL = "https://192.0.2.5:9443"
LAPTOP_ROWS = [{"slug": "lap-wt", "path": "/srv/mia/laptop/lap-wt", "repo": "edge", "branch": "lap"}]


def test_two_executors_open_on_their_own_base(team):
    """한 사람이 실행기 둘 — 워크트리마다 그 워크트리를 실은 실행기의 주소로 연다."""
    _second_executor(team, "mia", "laptop", LAPTOP_URL, LAPTOP_ROWS)
    code, loc, _ = _get(team, "mia", "/o/lap-wt")
    assert code == 302 and loc == LAPTOP_URL + "/?folder=" + urllib.parse.quote("/srv/mia/laptop/lap-wt", safe="")
    code, loc, _ = _get(team, "mia", "/o/i9-feat")
    assert code == 302 and loc.startswith(MIA_URL + "/?folder=")


def test_link_follows_reinstall(team):
    """다시 설치해 주소가 바뀌면(맥박이 새 주소를 싣는다) 링크가 따라간다 — 한 번 채우고 굳지 않는다."""
    executor_api.beat(team["mia"]["ex"], {"code_server_url": LAPTOP_URL})
    code, loc, _ = _get(team, "mia", "/o/i9-feat")
    assert code == 302 and loc.startswith(LAPTOP_URL + "/?folder=")


def test_person_override_only_with_one_executor(team):
    """사람 설정 `code.server_url` 은 실행기가 하나일 때만 실행기 주소 대신 쓴다 — 둘이면 어느 PC 인지 모른다."""
    c = tracker.connect()
    try:
        people.pref_set(c, "code.server_url", team["mia"]["uid"], "https://proxy.example.test/mia")
    finally:
        c.close()
    code, loc, _ = _get(team, "mia", "/o/i9-feat")
    assert code == 302 and loc.startswith("https://proxy.example.test/mia/?folder=")
    _second_executor(team, "mia", "laptop", LAPTOP_URL, LAPTOP_ROWS)
    code, loc, _ = _get(team, "mia", "/o/i9-feat")
    assert code == 302 and loc.startswith(MIA_URL + "/?folder=")
    code, loc, _ = _get(team, "mia", "/o/lap-wt")
    assert code == 302 and loc.startswith(LAPTOP_URL + "/?folder=")


def test_executor_without_url_gets_no_link(team):
    """주소 없는 실행기(code-server 를 못 갖춘 PC)의 워크트리는 링크가 없다 — 다른 실행기 주소로 열지 않는다."""
    _second_executor(team, "mia", "laptop", "", LAPTOP_ROWS)
    code, loc, body = _get(team, "mia", "/o/lap-wt")
    assert code == 404 and loc == "" and "code-server 주소가 없다" in body
    rows = codeopen.team_view(team["mia"]["uid"])
    assert "lap-wt" not in [x["slug"] for _l, t in codepick.team_tabs(rows) for x in t]


def test_stale_executor_rows_hidden(team):
    """꺼진 실행기(마지막 맥박이 `OFFLINE_SEC` 넘게 지남)의 목록은 버린다 — 그 PC 의 code-server 도 닿지 않고 목록이 옛것이다."""
    _second_executor(team, "mia", "laptop", LAPTOP_URL, LAPTOP_ROWS, now="2020-01-01T00:00:00")
    assert _get(team, "mia", "/o/lap-wt")[0] == 404
    assert "lap-wt" not in _get(team, "mia", "/o")[2]
    assert _get(team, "mia", "/o/i9-feat")[0] == 302


def test_team_picker_marks_main(team):
    """본체 표식은 알약 「본체」다(이슈 #1374 결정 43 — 옛 「★」)."""
    body = _get(team, "mia", "/o")[2]
    assert '<span class="pill idle">본체</span> <span data-fi="0">E</span>' in body and "★" not in body


def test_team_local_code_server_links_off(team):
    """콘솔 장비 경로를 여는 링크(「편집↗」·「code-server 그래프」)는 팀 모드에서 없다 — 보는 사람의 워크트리가 아니다."""
    assert codeopen.local_base() == ""
    assert codeopen.url_for("/srv/edge") is None
    assert gitlog._codeopen_url("/srv/edge") is None and gitlog._local_base() == ""
    assert codeview.extra_actions({"path": "/srv/edge"}, "develop", "", "f") == []


# ── people·설정 ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("v,ok", [
    ("http://127.0.0.1:8443", True), ("https://192.0.2.5:9443", True), ("https://cs.example.test/me/", True),
    ("https://[fd00::5]:8443", True),
    ("javascript:alert(1)", False), ("data:text/html,x", False), ("ftp://h", False), ("//h", False),
    ("http://h/a b", False), ('http://h/"x', False), ("http://h/<x>", False), ("https://h:8443/?folder=x", False),
    ("", False), (None, False),
])
def test_code_url_shape(v, ok):
    assert people.code_url_ok(v) is ok


def test_code_url_setting_is_person_and_team_only():
    s = defaults.spec("code.server_url")
    assert s.scope == "person" and s.team_only and "code.server_url" in people.PERSON_KEYS
    assert defaults.accepts("code.server_url", "") and defaults.accepts("code.server_url", MIA_URL)
    assert not defaults.accepts("code.server_url", "javascript:alert(1)")


# ── ④ 개인 모드 그대로 ─────────────────────────────────────────────────────

def test_personal_mode_unchanged(monkeypatch, code_server_base):
    """개인 모드는 콘솔 장비 git 과 `CODE_SERVER_BASE` 로 연다 — 실행기 목록이 DB 에 있어도 보지 않는다."""
    assert not config.is_team()
    c = tracker.connect()
    try:
        c.execute("UPDATE executor SET worktrees=?", (json.dumps([{"slug": "w06", "path": "/elsewhere/w06"}]),))
        c.commit()
    finally:
        c.close()
    monkeypatch.setattr(codeopen, "worktree_map", lambda repos=None: {"w06": ["/wt/w06"]})
    assert codeopen.local_base() == code_server_base
    with LiveConsole() as lc:
        code, loc, _ = lc.get_raw("/o/w06")
    assert code == 302 and loc == code_server_base + "/?folder=%2Fwt%2Fw06"


def test_settings_screen_saves_own_code_url(team_db):
    """설정 화면(사람 설정 칸)으로 자기 주소를 고친다 — 꼴 밖 값은 버리고 옛 값을 둔다. 남의 몫은 안 건드린다."""
    import settings_page
    mia, bob = team_db["mia"], team_db["bob"]
    auth.bind(auth.Principal(mia["uid"], "member", "cookie", csrf="c"))
    try:
        settings_page.handle_save({"code_server_url": ["https://192.0.2.5:9443"], "token": ["c"]})
        assert _pref(mia["uid"]) == "https://192.0.2.5:9443"
        settings_page.handle_save({"code_server_url": ["javascript:alert(1)"], "token": ["c"]})
        assert _pref(mia["uid"]) == "https://192.0.2.5:9443"
        assert "내 code-server 주소" in settings_page.render_page("c")
        assert "https://192.0.2.5:9443" in settings_page.render_page("c")      # 비밀값이 아니라 다시 보인다
    finally:
        auth.clear()
    assert _pref(bob["uid"]) == ""


def test_settings_screen_has_no_code_url_in_personal_mode():
    """개인 모드엔 이 칸이 없다(`team_only`) — 개인 모드 주소는 site.toml `code.server_url` 하나다."""
    import settings_page
    assert "내 code-server 주소" not in settings_page.render_page("t")
