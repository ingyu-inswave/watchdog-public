"""설치 기록과 갈래(`installrec.py`, 이슈 #20573 Task 1) — 갈래 판정 표, 기록 쓰기, 클론 공유 겹침, `main` 에 세우기,
`watchdog team leave|join` 끝에서 끝. 운영 `~/.watchdog` 는 건드리지 않는다 — 뿌리·DB·홈은 모두 `tmp_path` 에 둔다."""
import json
import os
import sqlite3
import subprocess

import pytest

import installrec
import team_fixture
import tracker

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WATCHDOG = os.path.join(WD, "bin", "watchdog")
GIT_ID = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")


# ── 도움 ──────────────────────────────────────────────────────────────

def _record(root, **kw):
    os.makedirs(root, exist_ok=True)
    data = {"src": "/x/clone", "release": "1.86", "at": "2026-12-21T09:00:00"}
    data.update(kw)
    with open(os.path.join(root, "install.json"), "w", encoding="utf-8") as f:
        json.dump(data, f)
    return data


def _raw(root):
    with open(os.path.join(root, "install.json"), encoding="utf-8") as f:
        return json.load(f)


def _db(path, *, ranges=True, state=None):
    """`setting` 표만 든 DB — 합류(`team.ranges`)와 상태(`team.state`)만 적는다."""
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE setting(key TEXT PRIMARY KEY, value TEXT)")
    if ranges:
        c.execute("INSERT INTO setting VALUES('team.ranges', ?)", (json.dumps(team_fixture.RANGES),))
    if state:
        c.execute("INSERT INTO setting VALUES('team.state', ?)", (state,))
    c.commit()
    c.close()
    return path


def _git(cwd, *args, check=True):
    p = subprocess.run(["git", *GIT_ID, *args], cwd=cwd, capture_output=True, text=True, timeout=60,
                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_GLOBAL": "/dev/null"})
    if check:
        assert p.returncode == 0, (args, p.stderr)
    return p.stdout.strip()


def _commit(repo, name, text="x"):
    with open(os.path.join(repo, name), "w", encoding="utf-8") as f:
        f.write(text)
    _git(repo, "add", name)
    _git(repo, "commit", "-q", "-m", name)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    """origin(bare) ← work 에서 커밋 둘을 밀고 → src 로 클론. 반환: (src, work, 첫 커밋)."""
    origin, work, src = (str(tmp_path / n) for n in ("origin.git", "work", "src"))
    os.makedirs(work)
    _git(work, "init", "-q", "-b", "main")
    first = _commit(work, "a.txt")
    _git(str(tmp_path), "init", "-q", "--bare", "-b", "main", origin)
    _git(work, "remote", "add", "origin", origin)
    _git(work, "push", "-q", "origin", "main")
    _git(str(tmp_path), "clone", "-q", origin, src)
    _commit(work, "b.txt")
    _git(work, "push", "-q", "origin", "main")
    _git(src, "fetch", "-q", "origin")          # origin/main 이 src 의 main 보다 한 커밋 앞
    return src, work, first


# ── 자리와 읽기 ───────────────────────────────────────────────────────

def test_path_and_read(tmp_path, monkeypatch):
    root = str(tmp_path / "wd")
    assert installrec.path(root) == os.path.join(root, "install.json")
    monkeypatch.setenv("WATCHDOG_HOME", root)
    assert installrec.path() == os.path.join(root, "install.json")
    assert installrec.read(root) == {}                       # 없다
    os.makedirs(root)
    with open(installrec.path(root), "w") as f:
        f.write("{깨짐")
    assert installrec.read(root) == {}                       # 깨졌다
    with open(installrec.path(root), "w") as f:
        f.write("[1]")
    assert installrec.read(root) == {}                       # 사전이 아니다
    _record(root, channel="team")
    assert installrec.read(root)["channel"] == "team"


# ── joined ────────────────────────────────────────────────────────────

def test_joined_table(tmp_path):
    assert installrec.joined(_db(str(tmp_path / "a.db"))) is True
    assert installrec.joined(_db(str(tmp_path / "b.db"), ranges=False)) is False
    assert installrec.joined(_db(str(tmp_path / "c.db"), state="ok")) is True
    assert installrec.joined(_db(str(tmp_path / "d.db"), state="refused")) is True    # 거절은 떠남이 아니다
    assert installrec.joined(_db(str(tmp_path / "e.db"), state="left")) is False
    assert installrec.joined(str(tmp_path / "없음.db")) is False                       # 못 열면 거짓
    assert not os.path.exists(tmp_path / "없음.db")                                    # 읽기만 한다 — 만들지 않는다
    (tmp_path / "f.db").write_text("sqlite 가 아니다")
    assert installrec.joined(str(tmp_path / "f.db")) is False


def test_joined_leaves_no_side_files(tmp_path):
    """닫힌 WAL DB 를 읽어도 `-wal`·`-shm` 을 남기지 않는다(설치의 dry-run·거절은 아무것도 쓰지 않는다). 쓰는 연결이 열려 있어
    합류가 아직 `-wal` 에만 있으면 그것까지 읽는다."""
    d = tmp_path / "d"
    d.mkdir()
    db = str(d / "wal.db")
    c = sqlite3.connect(db)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("CREATE TABLE setting(key TEXT PRIMARY KEY, value TEXT)")
    c.commit()
    c.close()
    assert installrec.joined(db) is False
    assert os.listdir(d) == ["wal.db"]
    c = sqlite3.connect(db)
    c.execute("INSERT INTO setting VALUES('team.ranges', ?)", (json.dumps(team_fixture.RANGES),))
    c.commit()
    assert installrec.joined(db) is True
    c.close()
    assert installrec.joined(db) is True and os.listdir(d) == ["wal.db"]


# ── 갈래 판정 표 ──────────────────────────────────────────────────────

@pytest.mark.parametrize("rec,db,want_channel,want_derive", [
    (None, "joined", "", "team"),                           # 기록 없음 — channel 은 모르고, derive 는 합류로 정한다
    (None, "left", "", "public"),
    ({"channel": "team"}, "left", "team", "team"),          # 칸이 맞으면 DB 와 상관없이 그 값
    ({"channel": "public"}, "joined", "public", "public"),
    ({}, "joined", "team", "team"),                         # 칸 없음 + 합류
    ({}, "left", "public", "public"),                       # 칸 없음 + 떠남
    ({}, "nodb", "public", "public"),                       # 칸 없음 + DB 없음
    ({"channel": "엉뚱"}, "joined", "team", "team"),        # 깨진 칸 — 없는 것과 같다
    ({"channel": 7}, "left", "public", "public"),
])
def test_channel_table(tmp_path, rec, db, want_channel, want_derive):
    root = str(tmp_path / "wd")
    os.makedirs(root)
    if rec is not None:
        _record(root, **rec)
    path = str(tmp_path / "t.db")
    if db != "nodb":
        _db(path, state="left" if db == "left" else None)
    assert installrec.channel(root, path) == want_channel
    assert installrec.derive(root, path) == want_derive


def test_channel_other_root_uses_its_own_db(tmp_path, monkeypatch):
    """자기 뿌리가 아닌 벌은 `<뿌리>/tracker.db` 로 합류를 본다(기본은 `tracker.DB_PATH`)."""
    mine, other = str(tmp_path / "mine"), str(tmp_path / "other")
    monkeypatch.setenv("WATCHDOG_HOME", mine)
    _record(mine)
    _record(other)
    _db(os.path.join(other, "tracker.db"))                   # 다른 벌은 합류
    assert installrec.channel(other) == "team"
    assert installrec.channel(mine) == "public"              # 자기 뿌리는 tracker.DB_PATH(시험 자리, 합류 표 없음)


# ── write_channel ─────────────────────────────────────────────────────

def test_write_channel_keeps_other_fields(tmp_path):
    root = str(tmp_path / "wd")
    assert installrec.write_channel("team", root) is False   # 기록이 없으면 만들지 않는다
    assert not os.path.exists(installrec.path(root))
    _record(root, flags=["no-systemd"], extra={"a": 1})
    before = _raw(root)
    assert installrec.write_channel("team", root) is True
    after = _raw(root)
    assert after.pop("channel") == "team" and after == before
    assert oct(os.stat(installrec.path(root)).st_mode & 0o777) == "0o600"
    assert installrec.write_channel("public", root) is True and _raw(root)["channel"] == "public"
    assert [n for n in os.listdir(root) if n != "install.json"] == []   # 임시 파일이 남지 않는다


def test_write_channel_refuses_broken_record(tmp_path):
    root = str(tmp_path / "wd")
    os.makedirs(root)
    with open(installrec.path(root), "w") as f:
        f.write("{깨짐")
    assert installrec.write_channel("team", root) is False
    assert open(installrec.path(root)).read() == "{깨짐"      # 깨진 기록을 덮지 않는다


# ── clash ─────────────────────────────────────────────────────────────

def _instances(home, entries):
    p = os.path.join(home, ".config", "watchdog", "instances.toml")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    text = "".join(f'[{n}]\nroot = "{r}"\ndeploy_dir = "{r}/dep"\nport = {8100 + i}\n\n'
                   for i, (n, r) in enumerate(entries.items()))
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


def test_clash(tmp_path):
    home = str(tmp_path / "home")
    clone = str(tmp_path / "clone")
    os.makedirs(clone)
    link = str(tmp_path / "link")
    os.symlink(clone, link)
    me = os.path.join(home, ".watchdog")                     # 기본 벌 — 자기
    pub = str(tmp_path / "pub")
    team = str(tmp_path / "team")
    same = str(tmp_path / "same")
    elsewhere = str(tmp_path / "elsewhere")
    _instances(home, {"pub": pub, "team": team, "same": same, "else": elsewhere})
    _record(me, src=clone, channel="team")
    _record(pub, src=clone, channel="public")                # 같은 클론, 다른 갈래
    _record(team, src=link, channel="public")                # 심링크로 같은 클론
    _record(same, src=clone, channel="team")                 # 같은 클론, 같은 갈래 — 괜찮다
    _record(elsewhere, src=str(tmp_path / "다른클론"), channel="public")
    got = installrec.clash(me, clone, "team", home=home)
    assert sorted(got) == sorted([pub, team])                # 다른 갈래 둘 — 같은 갈래(same)·다른 클론(else)은 아니다
    assert sorted(installrec.clash(me, link, "team", home=home)) == sorted([pub, team])   # 심링크로 가리켜도 같은 클론
    assert installrec.clash(me, clone, "public", home=home) == [same]
    assert sorted(installrec.clash(pub, clone, "public", home=home)) == sorted([me, same])  # 자기 뿌리(pub)는 뺀다

def test_clash_ignores_missing_list_and_records(tmp_path):
    home = str(tmp_path / "home")
    me = os.path.join(home, ".watchdog")
    assert installrec.clash(me, "/x/clone", "team", home=home) == []                  # 목록도 기록도 없다
    os.makedirs(os.path.join(home, ".watchdog"))
    _record(os.path.join(home, ".watchdog"), src="/x/clone", channel="team")
    assert installrec.clash(me, "/x/clone", "public", home=home) == []                # 자기 뿌리뿐이다


# ── to_main · main_cmd ────────────────────────────────────────────────

def test_main_cmd_quotes(tmp_path):
    cmd = installrec.main_cmd("/a b/c'd")
    assert cmd == "cd '/a b/c'\"'\"'d' && git checkout -B main --track origin/main"
    assert installrec.main_cmd("/plain") == "cd /plain && git checkout -B main --track origin/main"


def test_to_main_from_detached_head(repo):
    src, _work, first = repo
    _git(src, "checkout", "-q", "--detach", first)
    ok, why = installrec.to_main(src)
    assert (ok, why) == (True, "")
    assert _git(src, "symbolic-ref", "--short", "HEAD") == "main"
    assert _git(src, "rev-parse", "HEAD") == _git(src, "rev-parse", "origin/main")        # origin/main 위로 갔다


def test_to_main_already_on_main_does_nothing(repo):
    src, _work, _first = repo
    before = _git(src, "rev-parse", "HEAD")
    assert installrec.to_main(src) == (True, "")
    assert _git(src, "rev-parse", "HEAD") == before          # 앞선 origin/main 으로도 옮기지 않는다


def test_to_main_refuses_modified_file(repo):
    src, _work, first = repo
    _git(src, "checkout", "-q", "--detach", first)
    with open(os.path.join(src, "a.txt"), "w") as f:
        f.write("고침")
    ok, why = installrec.to_main(src)
    assert ok is False and why
    assert _git(src, "rev-parse", "HEAD") == first and open(os.path.join(src, "a.txt")).read() == "고침"


def test_to_main_ignores_untracked_file(repo):
    src, _work, first = repo
    _git(src, "checkout", "-q", "--detach", first)
    with open(os.path.join(src, "새.txt"), "w") as f:
        f.write("추적 안 함")
    assert installrec.to_main(src) == (True, "")


def test_to_main_refuses_local_commit_on_main(repo):
    src, _work, first = repo
    _commit(src, "mine.txt")                                 # main 위에 origin/main 에 없는 커밋
    _git(src, "checkout", "-q", "--detach", first)
    ok, why = installrec.to_main(src)
    assert ok is False and why
    assert _git(src, "rev-parse", "HEAD") == first           # 건드리지 않았다


def test_to_main_refuses_commit_on_detached_head(repo):
    src, _work, first = repo
    _git(src, "checkout", "-q", "--detach", first)
    _commit(src, "mine.txt")                                 # 떨어진 HEAD 위의 커밋 — 옮기면 잃는다
    head = _git(src, "rev-parse", "HEAD")
    ok, why = installrec.to_main(src)
    assert ok is False and why and _git(src, "rev-parse", "HEAD") == head


def test_to_main_without_origin(tmp_path):
    src = str(tmp_path / "solo")
    os.makedirs(src)
    _git(src, "init", "-q", "-b", "dev")
    _commit(src, "a.txt")
    ok, why = installrec.to_main(src)
    assert ok is False and "origin/main" in why
    assert installrec.to_main(str(tmp_path / "없는폴더"))[0] is False
    assert installrec.to_main(str(tmp_path))[0] is False    # git 저장소가 아니다


# ── after_leave · after_join (환경변수 뿌리) ──────────────────────────

@pytest.fixture
def home_env(tmp_path, monkeypatch):
    root = str(tmp_path / "wd")
    monkeypatch.setenv("WATCHDOG_HOME", root)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return root


def test_after_leave_without_record_is_empty(home_env):
    assert installrec.after_leave() == []
    assert not os.path.exists(installrec.path(home_env))


def test_after_leave_writes_public_and_moves_clone(home_env, repo):
    src, _work, first = repo
    _git(src, "checkout", "-q", "--detach", first)
    _record(home_env, src=src, channel="team")
    lines = installrec.after_leave()
    assert lines and all(isinstance(x, str) for x in lines)
    assert _raw(home_env)["channel"] == "public"
    assert _git(src, "symbolic-ref", "--short", "HEAD") == "main"


def test_after_leave_prints_command_when_git_refuses(home_env, repo):
    src, _work, first = repo
    _git(src, "checkout", "-q", "--detach", first)
    with open(os.path.join(src, "a.txt"), "w") as f:
        f.write("고침")
    _record(home_env, src=src, channel="team")
    lines = installrec.after_leave()
    assert _raw(home_env)["channel"] == "public"             # 갈래는 적고
    assert any(installrec.main_cmd(src) in x for x in lines)  # 클론은 그대로 두고 칠 명령만 찍는다
    assert _git(src, "rev-parse", "HEAD") == first


def test_after_leave_keeps_clone_shared_with_remaining_team(home_env, repo, tmp_path):
    """팀 벌 둘이 클론을 함께 쓰는데 하나만 떠나면 클론을 두고, 떠난 벌을 다른 클론에서 다시 깔라고 말한다."""
    src, _work, first = repo
    _git(src, "checkout", "-q", "--detach", first)
    _record(home_env, src=src, channel="team")
    other = str(tmp_path / "team2")
    _instances(str(tmp_path / "home"), {"team2": other})
    _record(other, src=src, channel="team")
    lines = installrec.after_leave()
    assert _raw(home_env)["channel"] == "public"
    assert _git(src, "rev-parse", "HEAD") == first and _git(src, "rev-parse", "--abbrev-ref", "HEAD") == "HEAD"
    assert any(other in x and "다시 깔아야" in x for x in lines)


def test_after_join_sets_team(home_env, tmp_path):
    assert installrec.after_join() == []                     # 기록이 없으면 아무것도
    _record(home_env, src=str(tmp_path / "clone"), channel="public")
    _db(str(tmp_path / "unused.db"))
    lines = installrec.after_join()
    assert _raw(home_env)["channel"] == "team"
    assert len(lines) == 1 and str(tmp_path / "clone" / "bin" / "install") + " --join " in lines[0]


def test_after_join_clash_writes_nothing(home_env, tmp_path):
    clone = str(tmp_path / "clone")
    os.makedirs(clone)
    _record(home_env, src=clone, channel="public")
    other = str(tmp_path / "pub2")
    home = str(tmp_path / "home")
    _instances(home, {"pub2": other})
    _record(other, src=clone, channel="public")
    # 이 벌이 팀으로 바뀌면 같은 클론을 쓰는 다른 갈래(pub2 는 public)와 갈린다 — 같은 갈래(public)끼리는 괜찮았다
    lines = installrec.after_join()
    assert len(lines) == 1 and other in lines[0]
    assert _raw(home_env)["channel"] == "public"


def test_after_join_noop_when_already_team(home_env, tmp_path):
    _record(home_env, src=str(tmp_path / "clone"), channel="team")
    before = open(installrec.path(home_env)).read()
    assert installrec.after_join() == []
    assert open(installrec.path(home_env)).read() == before


# ── CLI ───────────────────────────────────────────────────────────────

def test_cli_channel_and_derive(home_env, tmp_path, capsys):
    assert installrec.main(["channel"]) == 0
    assert capsys.readouterr().out.strip() == ""
    _record(home_env, channel="team")
    assert installrec.main(["channel"]) == 0
    assert capsys.readouterr().out.strip() == "team"
    assert installrec.main(["derive"]) == 0
    assert capsys.readouterr().out.strip() == "team"


def test_cli_check(tmp_path, capsys, monkeypatch):
    home = str(tmp_path / "home")
    monkeypatch.setenv("HOME", home)
    clone = str(tmp_path / "clone")
    os.makedirs(clone)
    me = os.path.join(home, ".watchdog")
    pub = str(tmp_path / "pub")
    _instances(home, {"pub": pub})
    _record(pub, src=clone, channel="public")
    assert installrec.main(["check", "--root", me, "--src", clone, "--channel", "team"]) == 2
    err = capsys.readouterr().err
    assert pub in err and "클론" in err
    assert installrec.main(["check", "--root", me, "--src", clone, "--channel", "public"]) == 0
    # `--keep`(갱신) — 이미 그 클론으로 깔려 있던 벌이면 알리고 잇고, 처음 까는 벌이면 그대로 거절한다
    keep = ["check", "--root", me, "--src", clone, "--channel", "team", "--keep"]
    assert installrec.main(keep) == 2
    capsys.readouterr()
    _record(me, src=clone)
    assert installrec.main(keep) == 0 and "주의: " in capsys.readouterr().err
    assert installrec.main(keep[:-1]) == 2


# ── watchdog team leave|join 끝에서 끝 ────────────────────────────────

def _run_team(tmp_path, root, *args, extra=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env.update({"HOME": str(tmp_path / "home"), "WATCHDOG_HOME": root, "WATCHDOG_SITE": os.environ["WATCHDOG_SITE"],
                "WATCHDOG_TRACKER_DB": os.path.join(root, "tracker.db"), "WATCHDOG_PLUGIN_PATH": "",
                "WATCHDOG_PLUGINS": "", "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_GLOBAL": "/dev/null",
                **(extra or {})})
    return subprocess.run([WATCHDOG, "team", *args], capture_output=True, text=True, env=env, timeout=60)


def _joined_console(root):
    os.makedirs(root, exist_ok=True)
    c = tracker.connect(os.path.join(root, "tracker.db"))
    try:
        team_fixture.joined(c)
    finally:
        c.close()


def test_leave_end_to_end_with_record(tmp_path, repo):
    src, _work, first = repo
    _git(src, "checkout", "-q", "--detach", first)
    root = str(tmp_path / "wd")
    _joined_console(root)
    _record(root, src=src, channel="team")
    p = _run_team(tmp_path, root, "leave")
    assert p.returncode == 0, p.stderr
    assert "팀을 떠났다" in p.stdout and "main" in p.stdout            # 하던 일 줄 뒤에 갈래·클론 줄이 더 붙는다
    assert _raw(root)["channel"] == "public"
    assert _git(src, "symbolic-ref", "--short", "HEAD") == "main"


def test_leave_end_to_end_git_refusal_still_zero(tmp_path, repo):
    src, _work, first = repo
    _git(src, "checkout", "-q", "--detach", first)
    with open(os.path.join(src, "a.txt"), "w") as f:
        f.write("고침")
    root = str(tmp_path / "wd")
    _joined_console(root)
    _record(root, src=src, channel="team")
    p = _run_team(tmp_path, root, "leave")
    assert p.returncode == 0, p.stderr
    assert installrec.main_cmd(src) in p.stdout and _raw(root)["channel"] == "public"


def test_leave_end_to_end_without_record(tmp_path):
    root = str(tmp_path / "wd")
    _joined_console(root)
    p = _run_team(tmp_path, root, "leave")
    assert p.returncode == 0, p.stderr
    assert "팀을 떠났다" in p.stdout
    assert not os.path.exists(installrec.path(root))                  # 기록을 만들지 않는다


def test_leave_preview_does_not_touch_record(tmp_path, repo):
    src, _work, first = repo
    _git(src, "checkout", "-q", "--detach", first)
    root = str(tmp_path / "wd")
    _joined_console(root)
    _record(root, src=src, channel="team")
    p = _run_team(tmp_path, root, "leave", "--purge")                 # --yes 없음 — 미리 보기
    assert p.returncode == 1
    assert _raw(root)["channel"] == "team"
    assert _git(src, "rev-parse", "HEAD") == first


def test_leave_never_joined_team_channel_goes_public(tmp_path, repo):
    """합류에 한 번도 성공하지 못한 팀 갈래 설치도 떠나기로 공개 갈래에 돌아간다."""
    src, _work, first = repo
    _git(src, "checkout", "-q", "--detach", first)
    root = str(tmp_path / "wd")
    os.makedirs(root)
    _record(root, src=src, channel="team")
    p = _run_team(tmp_path, root, "leave", "--purge", "--yes")
    assert p.returncode == 0, p.stderr
    assert "지울 팀 사본이 없다" in p.stdout
    assert _raw(root)["channel"] == "public"
    assert _git(src, "symbolic-ref", "--short", "HEAD") == "main"


def test_leave_never_joined_preview_changes_nothing(tmp_path, repo):
    """`--purge` 만 준 것은 미리 보기다 — 합류한 적이 없어도 갈래와 클론을 그대로 둔다."""
    src, _work, first = repo
    _git(src, "checkout", "-q", "--detach", first)
    root = str(tmp_path / "wd")
    os.makedirs(root)
    _record(root, src=src, channel="team")
    p = _run_team(tmp_path, root, "leave", "--purge")
    assert p.returncode == 1 and "합류한 적이 없어" in p.stderr
    assert _raw(root)["channel"] == "team"
    assert _git(src, "rev-parse", "--abbrev-ref", "HEAD") == "HEAD"


def test_leave_never_joined_public_stays_error(tmp_path):
    root = str(tmp_path / "wd")
    os.makedirs(root)
    _record(root, channel="public")
    p = _run_team(tmp_path, root, "leave")
    assert p.returncode == 1 and "합류하지 않았다" in p.stderr
    assert _raw(root)["channel"] == "public"


# ── watchdog team join 끝에서 끝(서버는 하위 프로세스, 루프백) ────────

@pytest.fixture
def srv(tmp_path):
    from team_server import ServerProc
    s = ServerProc(tmp_path)
    yield s
    s.close()


def _run_join(tmp_path, root, env_extra=None):
    """`bin/team join` — 콘솔 DB·뿌리·홈은 임시 자리, 서버 주소는 `console_site` 가 쓴 사이트 설정."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env.update({"HOME": str(tmp_path / "home"), "WATCHDOG_HOME": root, "WATCHDOG_SITE": os.environ["WATCHDOG_SITE"],
                "WATCHDOG_TRACKER_DB": os.path.join(root, "tracker.db"), "WATCHDOG_PLUGIN_PATH": "",
                "WATCHDOG_PLUGINS": "", **(env_extra or {})})
    return subprocess.run([WATCHDOG, "team", "join"], capture_output=True, text=True, env=env, timeout=60)


def _join_fixture(tmp_path, monkeypatch, srv):
    from team_server import console_site
    import teamrange
    console_site(tmp_path, monkeypatch, srv)
    root = str(tmp_path / "wd")
    os.makedirs(root)
    c = tracker.connect(os.path.join(root, "tracker.db"))
    try:
        teamrange.reserve(c)
    finally:
        c.close()
    return root


def test_join_end_to_end_sets_team_channel(srv, tmp_path, monkeypatch):
    """손으로 합류에 성공하면 갈래를 `team` 으로 적는다(설치 기록이 있을 때만)."""
    root = _join_fixture(tmp_path, monkeypatch, srv)
    _record(root, src=str(tmp_path / "clone"), channel="public")
    p = _run_join(tmp_path, root)
    assert p.returncode == 0, p.stderr
    assert p.stdout.startswith("합류: 서버 ") and "team" in p.stdout
    assert _raw(root)["channel"] == "team"


def test_join_end_to_end_installing_leaves_channel(srv, tmp_path, monkeypatch):
    """`bin/install --join` 이 부른 합류(`WATCHDOG_INSTALLING`)는 갈래를 건드리지 않는다 — install 이 스스로 적는다."""
    root = _join_fixture(tmp_path, monkeypatch, srv)
    _record(root, src=str(tmp_path / "clone"), channel="public")
    p = _run_join(tmp_path, root, {"WATCHDOG_INSTALLING": "1"})
    assert p.returncode == 0, p.stderr
    assert _raw(root)["channel"] == "public"


def test_join_end_to_end_without_record_makes_none(srv, tmp_path, monkeypatch):
    root = _join_fixture(tmp_path, monkeypatch, srv)
    p = _run_join(tmp_path, root)
    assert p.returncode == 0, p.stderr
    assert not os.path.exists(installrec.path(root))
