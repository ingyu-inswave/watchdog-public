"""팀 콘솔 P1(이슈 #1153) Task 2 — `repos.py` 등록·선언 읽기·검증·조립·신뢰 검사.

테스트 파일은 저장소 키 리터럴 그물 밖이다(그물은 `repos.py`·`work.py` 원문만 본다) — 하위 설계 5 의
선언 원문을 글자 그대로 둔다."""
import json
import os
import subprocess
import sys
import textwrap

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import config  # noqa: E402
import repos  # noqa: E402
import tracker  # noqa: E402

MINIMAL = textwrap.dedent("""\
    schema = 1

    [repo]
    base = "develop"

    [gate]
    cmd = ["bin/t"]
    """)

# 하위 설계 5 의 2.1 — `[submit]` 절은 뺐다(`test_submit_*` 이 따로 잰다).
EDGE_MANIFEST = textwrap.dedent("""\
    schema = 1

    [repo]
    label = "EdgeSquare"
    base = "develop"

    [gate]                              # 개인 큐 게이트(지금 머지 큐 게이트 그대로)
    cmd = ["bin/esq-test"]
    cwd = ""
    marks = ["test task : 실행됨", "jsTest task : 실행됨", "warInitBuild : 실행됨"]
    slots = true

    [gate.remote]                       # 개인 모드와, 주인이 원격을 켠 팀 실행기만 읽는다
    client = "bin/pc-run"
    args = ["esq-test", "--priority", "merge", "--wait", "--deadline", "720"]

    [push]                              # 개인 모드만 읽는다(하위 설계 4 의 10절)
    how = "batch"
    job = "edge-push"
    window = true

    [code]
    snapshot_exclude = ["agent-win"]    # 지금 config.py 의 CODE_SNAPSHOT_EXCLUDE_DIRS["edge"]

    [[on.push]]
    key = "ci-check"
    action = "plugin"                   # 플러그인이 등록한 러너를 부른다(6.3)
    run = "edgesquare.esq-ci-check"
    after = 900

    [[on.push]]
    key = "ci-repair"
    action = "plugin"
    run = "edgesquare.esq-ci-repair"
    after = 1500
    """)

EDGE_SUBMIT = textwrap.dedent("""\

    [submit]                            # 팀 큐 게이트(하위 설계 4 의 5.2). 팀 모드만 읽는다
    gate = ["bin/submit-gate"]
    cwd = ""
    marks = ["submit-gate 판정 : 초록"]
    timeout = 5400
    """)

# 하위 설계 5 의 2.4 원문.
HOME_MANIFEST = textwrap.dedent("""\
    schema = 1

    [repo]
    label = "claude-home"
    base = "main"

    [gate]
    cmd = ["bin/claude-test"]
    cwd = "tools/watchdog"
    marks = ["pytest : 실행됨", "hooks : 실행됨", "diff-report : 실행됨", "laptop-run : 실행됨",
             "plugin-edgesquare : 실행됨", "plugin-personal : 실행됨", "판정 : 초록"]
    slots = false

    [gate.remote]
    client = "tools/laptop-run/bin/laptop-run"
    args = ["claude-test", "--priority", "merge", "--wait", "--deadline", "720"]

    [push]
    how = "direct"
    window = false
    after_merge = true

    [deploy]
    cmd = ["bin/deploy-console"]
    cwd = "tools/watchdog"
    timeout = 300

    [code]
    snapshot_exclude = ["projects", ".local/evolving-ui-backups"]
    """)


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


# ------------------------------------------------------------------ git 도우미

def _git(cwd, *args):
    return subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=t", "-c", "user.email=t@t",
         "-C", str(cwd), *args],
        check=True, capture_output=True, text=True)


def _remote_with_manifest(tmp_path, text, *, base="develop", path=".watchdog/repo.toml",
                          name="r"):
    """bare 원격 + 클론. 선언을 원격 base 에 커밋해 두고 클론 경로를 돌려준다."""
    origin = tmp_path / f"{name}-origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", base, str(origin)], check=True)
    clone = tmp_path / f"{name}-clone"
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True,
                   capture_output=True)
    _git(clone, "checkout", "-q", "-B", base)
    f = clone / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    _git(clone, "add", path)
    _git(clone, "commit", "-q", "-m", "manifest")
    _git(clone, "push", "-q", "-u", "origin", base)
    return clone


def _push_change(clone, text, *, base="develop", path=".watchdog/repo.toml"):
    (clone / path).write_text(text, encoding="utf-8")
    _git(clone, "commit", "-q", "-am", "change")
    _git(clone, "push", "-q", "origin", base)


# ------------------------------------------------------------------ validate_manifest

def test_validate_minimal_ok():
    m, err = repos.validate_manifest(MINIMAL, base="develop")
    assert err == ""
    assert m["gate"]["slots"] is False
    assert m["gate"]["cwd"] == "" and m["gate"]["marks"] == []
    assert m["code"]["snapshot_exclude"] == []


def test_validate_rejects_unknown_key():
    m, err = repos.validate_manifest(MINIMAL + '\n[submitt]\ngate = ["bin/x"]\n', base="develop")
    assert m is None
    assert "submitt" in err and "schema 밖 키" in err


SUBMIT_EDGE = MINIMAL + EDGE_SUBMIT


def test_submit_section_accepted_in_personal_mode():
    """EdgeSquare 꼴 `[submit]` 이 검증을 통과한다 — 개인 모드는 이 절을 읽지 않는다."""
    m, err = repos.validate_manifest(SUBMIT_EDGE, base="develop")
    assert err == "" and m is not None
    assert m["submit"]["gate"] == ["bin/submit-gate"]
    spec, err = repos.spec_of(*_rows(SUBMIT_EDGE, base="develop"), {})
    assert err == "" and spec["gate"] == ["bin/t"]                  # 개인 게이트는 [gate] 그대로


def test_submit_falls_back_to_gate():
    m, _ = repos.validate_manifest(MINIMAL.replace('cmd = ["bin/t"]',
                                                   'cmd = ["bin/t"]\ncwd = "sub"\nmarks = ["ok : 초록"]'),
                                   base="develop")
    assert repos.submit_of(m) == {"cmd": ["bin/t"], "cwd": "sub", "marks": ["ok : 초록"], "timeout": 1200}
    spec, _ = repos.spec_of(*_rows(MINIMAL, base="develop"), {})
    assert spec["submit"] == {"cmd": ["bin/t"], "cwd": "", "marks": [], "timeout": 1200}


def test_submit_section_values_and_defaults():
    m, _ = repos.validate_manifest(SUBMIT_EDGE, base="develop")
    assert repos.submit_of(m) == {"cmd": ["bin/submit-gate"], "cwd": "",
                                  "marks": ["submit-gate 판정 : 초록"], "timeout": 5400}
    short = MINIMAL + '\n[submit]\ngate = ["bin/g"]\nmarks = ["m"]\n'
    m, _ = repos.validate_manifest(short, base="develop")
    assert repos.submit_of(m) == {"cmd": ["bin/g"], "cwd": "", "marks": ["m"], "timeout": 5400}
    # 반환은 사본이다 — 부른 쪽이 고쳐도 검증한 사전이 안 바뀐다
    out = repos.submit_of(m)
    out["cmd"].append("x")
    assert m["submit"]["gate"] == ["bin/g"]
    spec, _ = repos.spec_of(*_rows(short, base="develop"), {})
    assert spec["submit"] == {"cmd": ["bin/g"], "cwd": "", "marks": ["m"], "timeout": 5400}


def test_submit_gate_without_marks_is_error():
    for body in ('gate = ["bin/g"]\n', 'gate = ["bin/g"]\nmarks = []\n'):
        m, err = repos.validate_manifest(MINIMAL + "\n[submit]\n" + body, base="develop")
        assert m is None and "[submit] gate 에는 marks 가 있어야 한다" in err, err


def test_submit_unknown_key_blocks():
    m, err = repos.validate_manifest(MINIMAL + '\n[submit]\ngate = ["g"]\nmarks = ["m"]\nfoo = 1\n',
                                     base="develop")
    assert m is None and "schema 밖 키: submit.foo" in err


@pytest.mark.parametrize("body,needle", [
    ('marks = ["m"]\n', "submit.gate"),                                 # gate 없음
    ('gate = []\nmarks = ["m"]\n', "submit.gate"),
    ('gate = ["g"]\nmarks = "m"\n', "submit.marks"),
    ('gate = ["g"]\nmarks = ["m"]\ncwd = 3\n', "submit.cwd"),
    ('gate = ["g"]\nmarks = ["m"]\ntimeout = 0\n', "submit.timeout"),
    ('gate = ["g"]\nmarks = ["m"]\ntimeout = "9"\n', "submit.timeout"),
])
def test_submit_type_errors(body, needle):
    m, err = repos.validate_manifest(MINIMAL + "\n[submit]\n" + body, base="develop")
    assert m is None and needle in err, err


def test_validate_rejects_unknown_nested_key():
    m, err = repos.validate_manifest(MINIMAL.replace('cmd = ["bin/t"]', 'cmd = ["bin/t"]\nfoo = 1'),
                                     base="develop")
    assert m is None and "gate.foo" in err


def test_validate_base_mismatch():
    m, err = repos.validate_manifest(MINIMAL.replace('"develop"', '"main"'), base="develop")
    assert m is None and "base" in err


@pytest.mark.parametrize("text,needle", [
    ("schema = 1\n[gate]\ncmd=['x']\n", "repo"),                           # [repo] 없음
    ("schema = 2\n[repo]\nbase='develop'\n[gate]\ncmd=['x']\n", "schema"),  # schema 1 아님
    ("[repo]\nbase='develop'\n[gate]\ncmd=['x']\n", "schema"),              # schema 없음
    ("schema = 1\n[repo]\nbase='develop'\n[gate]\ncmd=[]\n", "gate.cmd"),   # 빈 명령
    ("schema = 1\n[repo]\nbase='develop'\n[gate]\ncwd=''\n", "gate.cmd"),   # 명령 없음
    ("schema = 1\n[repo]\nbase='develop'\n[gate]\ncmd='x'\n", "gate.cmd"),  # 문자열 명령
    ("schema = 1\n[repo]\nbase = \n", "TOML"),                               # TOML 오류
])
def test_validate_required_and_types(text, needle):
    m, err = repos.validate_manifest(text, base="develop")
    assert m is None and needle in err


def test_validate_push_and_remote_rules():
    bad_how = MINIMAL + '[push]\nhow = "sometimes"\n'
    no_job = MINIMAL + '[push]\nhow = "batch"\n'
    half_remote = MINIMAL + '[gate.remote]\nclient = "bin/r"\n'
    bad_timeout = MINIMAL + '[deploy]\ncmd = ["d"]\ntimeout = 0\n'
    for text, needle in ((bad_how, "push.how"), (no_job, "push.job"),
                         (half_remote, "gate.remote.args"), (bad_timeout, "deploy.timeout")):
        m, err = repos.validate_manifest(text, base="develop")
        assert m is None and needle in err, (text, err)


def test_validate_jobs_actions():
    cases = (
        '[[jobs]]\nkey = "a"\naction = "command"\nrun = "bin/x"\n',      # command 에 str run
        '[[jobs]]\nkey = "a"\naction = "plugin"\nrun = ["p.j"]\n',       # plugin 에 list run
        '[[jobs]]\nkey = "a"\naction = "session"\n',                     # session 에 prompt 없음
    )
    for tail in cases:
        m, err = repos.validate_manifest(MINIMAL + tail, base="develop")
        assert m is None and err, tail


def test_validate_jobs_keys_and_when():
    ok = MINIMAL + textwrap.dedent("""\
        [[jobs]]
        key = "nightly-full"
        name = "야간"
        action = "command"
        run = ["bin/nightly-full"]
        when = [{ dow = "mon-fri", at = "02:00" }]
        timeout = 3600
        lock = true

        [[jobs]]
        key = "ask"
        action = "session"
        prompt = "확인해라"
        """)
    m, err = repos.validate_manifest(ok, base="develop")
    assert err == "" and [j["key"] for j in m["jobs"]] == ["nightly-full", "ask"]
    dup = ok.replace('key = "ask"', 'key = "nightly-full"')
    m, err = repos.validate_manifest(dup, base="develop")
    assert m is None and "nightly-full" in err
    badkey = ok.replace('key = "ask"', 'key = "a b"')
    assert repos.validate_manifest(badkey, base="develop")[0] is None
    badwhen = ok.replace('at = "02:00"', 'at = "02:00", tz = "x"')
    m, err = repos.validate_manifest(badwhen, base="develop")
    assert m is None and "tz" in err
    no_when_on_merge = MINIMAL + '[[on.merge]]\nkey="m"\naction="command"\nrun=["x"]\nwhen=[]\n'
    m, err = repos.validate_manifest(no_when_on_merge, base="develop")
    assert m is None and "on.merge[0].when" in err
    after_on_merge = MINIMAL + '[[on.merge]]\nkey="m"\naction="command"\nrun=["x"]\nafter=1\n'
    assert repos.validate_manifest(after_on_merge, base="develop")[0] is None
    bad_on = MINIMAL + '[[on.tag]]\nkey="m"\naction="command"\nrun=["x"]\n'
    m, err = repos.validate_manifest(bad_on, base="develop")
    assert m is None and "on.tag" in err


def test_validate_on_push_after_default():
    # 계획 글의 예시 키 "c" 는 한 글자라 KEY_RE(2~32자)에 걸린다 — 표의 규칙(키 형식 KEY_RE)을 따라 "ci".
    # 빠진 `after` 는 채우지 않는다(P2 결정 6 — plugin 동작이면 카탈로그 항목의 `after` 를 쓴다).
    m, err = repos.validate_manifest(
        MINIMAL + '[[on.push]]\nkey = "ci"\naction = "plugin"\nrun = "p.j"\n', base="develop")
    assert err == ""
    assert "after" not in m["on"]["push"][0]
    m, err = repos.validate_manifest(
        MINIMAL + '[[on.push]]\nkey = "ci"\naction = "plugin"\nrun = "p.j"\nafter = -1\n',
        base="develop")
    assert m is None and "after" in err


def test_validate_detach_only_on_merge_command():
    """`detach` 는 `on.merge` 의 `command` 작업에만, 참·거짓으로, `lock = true` 없이 쓴다(이슈 #2380). 어기면 선언 오류다."""
    import repo_jobs
    ok = MINIMAL + ('[[on.merge]]\nkey = "pub"\naction = "command"\nrun = ["x"]\ndetach = true\n'
                    '[[on.push]]\nkey = "ci"\naction = "command"\nrun = ["y"]\n')
    m, err = repos.validate_manifest(ok, base="develop")
    assert err == "" and m["on"]["merge"][0]["detach"] is True
    assert repo_jobs.find(m, "merge", "pub").detach is True
    assert repo_jobs.find(m, "push", "ci").detach is False
    plain = MINIMAL + '[[on.merge]]\nkey = "pub"\naction = "command"\nrun = ["x"]\n'
    assert repo_jobs.find(repos.validate_manifest(plain, base="develop")[0], "merge", "pub").detach is False
    cases = (
        ('[[jobs]]\nkey = "pub"\naction = "command"\nrun = ["x"]\ndetach = true\n', "jobs[0].detach"),
        ('[[on.push]]\nkey = "pub"\naction = "command"\nrun = ["x"]\ndetach = true\n', "on.push[0].detach"),
        ('[[on.merge]]\nkey = "pub"\naction = "session"\nprompt = "p"\ndetach = true\n', "on.merge[0].detach"),
        ('[[on.merge]]\nkey = "pub"\naction = "plugin"\nrun = "p.j"\ndetach = true\n', "on.merge[0].detach"),
        ('[[on.merge]]\nkey = "pub"\naction = "command"\nrun = ["x"]\ndetach = true\nlock = true\n',
         "on.merge[0].detach"),
        ('[[on.merge]]\nkey = "pub"\naction = "command"\nrun = ["x"]\ndetach = "yes"\n', "on.merge[0].detach"),
    )
    for tail, needle in cases:
        m, err = repos.validate_manifest(MINIMAL + tail, base="develop")
        assert m is None and needle in err, (tail, err)


def test_bad_when_blocks_manifest():
    """`when` 의 요일·시각이 꼴 밖이면 그 작업만 빠지는 것이 아니라 선언 오류로 저장소를 막는다(R6)."""
    job = '[[jobs]]\nkey = "nightly"\naction = "command"\nrun = ["x"]\nwhen = [{when}]\n'
    for slot, needle in (('{ dow = "mon-fri", at = "25:00" }', "jobs[0].when[0].at"),
                         ('{ dow = "mon-fri", at = "2:00" }', "jobs[0].when[0].at"),
                         ('{ dow = "mon-fri" }', "jobs[0].when[0].at"),
                         ('{ dow = "fri-mon", at = "02:00" }', "jobs[0].when[0].dow"),
                         ('{ dow = "xyz", at = "02:00" }', "jobs[0].when[0].dow"),
                         ('{ dow = 1, at = "02:00" }', "jobs[0].when[0].dow")):
        m, err = repos.validate_manifest(MINIMAL + job.replace("{when}", slot), base="develop")
        assert m is None and needle in err, (slot, err)
    m, err = repos.validate_manifest(MINIMAL + job.replace("{when}", '{ at = "23:59" }'), base="develop")
    assert err == "" and m["jobs"][0]["when"] == [{"at": "23:59"}]


def test_task_keys_unique_across_sections():
    """행 키(`repo.<저장소>.<작업>`)에 트리거가 없으니 작업 키는 절 사이에서도 하나다."""
    text = (MINIMAL + '[[jobs]]\nkey = "dup"\naction = "command"\nrun = ["x"]\n'
            '[[on.merge]]\nkey = "dup"\naction = "command"\nrun = ["y"]\n')
    m, err = repos.validate_manifest(text, base="develop")
    assert m is None and "dup" in err and "키 중복" in err


def test_validate_migration_examples():
    m, err = repos.validate_manifest(EDGE_MANIFEST, base="develop")
    assert err == "", err
    assert m["code"]["snapshot_exclude"] == ["agent-win"]
    assert [j["after"] for j in m["on"]["push"]] == [900, 1500]
    m, err = repos.validate_manifest(HOME_MANIFEST, base="main")
    assert err == "", err
    assert m["push"]["after_merge"] is True and m["deploy"]["timeout"] == 300
    # `[submit]` 이 붙은 2.1 원문 전체도 통과한다(P5 Task 2).
    m, err = repos.validate_manifest(EDGE_MANIFEST + EDGE_SUBMIT, base="develop")
    assert err == "", err
    assert repos.submit_of(m) == {"cmd": ["bin/submit-gate"], "cwd": "",
                                  "marks": ["submit-gate 판정 : 초록"], "timeout": 5400}


# ------------------------------------------------------------------ read_manifest

def test_read_manifest_from_origin_base(tmp_path):
    clone = _remote_with_manifest(tmp_path, MINIMAL)
    # 작업본을 망가뜨리고 커밋하지 않은 채로도 원격본을 읽는다.
    (clone / ".watchdog/repo.toml").write_text("깨진 = [", encoding="utf-8")
    sha, text, err = repos.read_manifest(str(clone), "develop", ".watchdog/repo.toml")
    assert err == ""
    assert text == MINIMAL
    assert sha == _git(clone, "rev-parse", "origin/develop").stdout.strip()


def test_read_manifest_ignores_local_unpushed_commit(tmp_path):
    clone = _remote_with_manifest(tmp_path, MINIMAL)
    (clone / ".watchdog/repo.toml").write_text("깨진 = [", encoding="utf-8")
    _git(clone, "commit", "-q", "-am", "local only")
    sha, text, err = repos.read_manifest(str(clone), "develop", ".watchdog/repo.toml")
    assert err == "" and text == MINIMAL


def test_read_manifest_missing_file(tmp_path):
    clone = _remote_with_manifest(tmp_path, MINIMAL)
    sha, text, err = repos.read_manifest(str(clone), "develop", ".watchdog/other.toml")
    assert err and text == ""
    assert sha  # base 는 읽혔다


def test_read_manifest_no_origin_base(tmp_path):
    clone = _remote_with_manifest(tmp_path, MINIMAL)
    sha, text, err = repos.read_manifest(str(clone), "release", ".watchdog/repo.toml")
    assert err and sha == "" and text == ""
    sha, text, err = repos.read_manifest(str(tmp_path / "없는-자리"), "develop",
                                         ".watchdog/repo.toml")
    assert err and sha == "" and text == ""


# ------------------------------------------------------------------ 등록

def test_add_rejects_bad_key_and_duplicate(conn):
    row = repos.add(conn, "r1", github="o/n", base="develop", label="R1")
    assert row["key"] == "r1" and row["enabled"] == 1
    assert row["manifest_path"] == repos.DEFAULT_MANIFEST
    for bad in ("a", "-x", "a b", "x" * 40, "", "aa\n", "r9\n"):
        with pytest.raises(ValueError):
            repos.add(conn, bad, github="o/n", base="develop")
    with pytest.raises(ValueError):
        repos.add(conn, "r1", github="o/n", base="develop")
    with pytest.raises(ValueError):
        repos.add(conn, "r2", github="o/n", base="")
    with pytest.raises(ValueError):
        repos.add(conn, "r3", github="o/n", base="develop", project_key="없는프로젝트")
    assert [r["key"] for r in repos.rows(conn)] == ["r1"]


def test_add_links_project_and_set_default(conn):
    tracker.project_create(conn, "proj", "프로젝트")
    row = repos.add(conn, "r1", github="o/n", base="develop", project_key="proj")
    assert row["project_id"] == tracker.project_get(conn, "proj")["id"]
    repos.set_default(conn, "proj", "r1")
    assert tracker.project_get(conn, "proj")["default_repo"] == "r1"
    with pytest.raises(ValueError):
        repos.set_default(conn, "proj", "없음")
    with pytest.raises(ValueError):
        repos.set_default(conn, "없는프로젝트", "r1")
    repos.set_default(conn, "proj", "")
    assert tracker.project_get(conn, "proj")["default_repo"] == ""


def test_화면에서_프로젝트_기본을_정하고_바꾸고_푼다(conn, monkeypatch):
    """고른 값으로 그 프로젝트의 안 고른 이슈가 풀린다. 못 고르는 저장소와 없는 프로젝트는 아무것도 안 쓴다."""
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "r1")
    pid = tracker.project_create(conn, "proj", "프로젝트")
    for key in ("r1", "r2", "nt"):
        repos.add(conn, key, github=f"o/{key}", base="main")
    monkeypatch.setattr(repos, "launch_path", lambda c, key, **kw: key if key != "nt" else (_ for _ in ()).throw(
        repos.NoLaunchRepo("길게", "폴더 신뢰가 없다")))
    iid, own = tracker.create(conn, "안 고름", size="S"), tracker.create(conn, "고름", size="S", tags="repo:r1")
    for i in (iid, own):
        conn.execute("INSERT INTO issue_project(issue_id, project_id) VALUES(?,?)", (i, pid))
    conn.commit()

    def now():
        return repos.repo_key_for(conn, iid), repos.repo_key_for(conn, own), tracker.project_get(conn, "proj")["updated"]
    for key, changed in (("r2", True), ("r2", False), ("r1", True), ("", True), ("", False), ("r2", True)):
        was = now()
        assert repos.pick_default(conn, "proj", key) is changed
        assert now()[:2] == (key, "r1") and (changed or now() == was) and not conn.in_transaction
    was = now()
    for project, key, err in (("proj", "zz", repos.PickRefused), ("proj", "nt", repos.PickRefused), ("없다", "r1", ValueError), ("", "", ValueError)):
        with pytest.raises(err) as e:
            repos.pick_default(conn, project, key)
        assert getattr(e.value, "code", None) == {"zz": 400, "nt": 409}.get(key) and now() == was and not conn.in_transaction
    repos.set_default(conn, "proj", "nt")                                # CLI 는 못 띄우는 저장소도 받고, 화면도 그 값을 그대로 두는 것은 된다
    assert repos.pick_default(conn, "proj", "nt") is False and now()[0] == "nt"


def test_프로젝트_기본_목록은_키와_이름을_낸다(conn):
    repos.add(conn, "r1", github="o/n", base="main")
    for key, name in (("pb", "나"), ("pa", "가"), ("pd", "다"), ("pe", "라")):
        tracker.project_create(conn, key, name)
    for key in ("pb", "pd"):
        repos.set_default(conn, key, "r1")
    conn.execute("UPDATE project SET state='done' WHERE key IN ('pd', 'pe')")
    assert repos.project_defaults(conn) == [("pa", "가", ""), ("pb", "나", "r1"), ("pd", "다", "r1")]      # 끝난 것은 기본이 있을 때만


def test_disable_keeps_row(conn):
    repos.add(conn, "r1", github="o/n", base="develop")
    repos.add(conn, "r2", github="o/m", base="main")
    repos.set_enabled(conn, "r1", False)
    assert repos.get(conn, "r1")["enabled"] == 0
    assert [r["key"] for r in repos.rows(conn)] == ["r1", "r2"]
    assert [r["key"] for r in repos.rows(conn, enabled_only=True)] == ["r2"]
    repos.set_enabled(conn, "r1", True)
    assert repos.get(conn, "r1")["enabled"] == 1
    with pytest.raises(ValueError):
        repos.set_enabled(conn, "없음", True)
    assert repos.get(conn, "없음") is None


def test_bind_creates_and_moves(conn):
    repos.add(conn, "r1", github="o/n", base="develop")
    repos.bind(conn, "r1", "local", "/a")
    er = conn.execute("SELECT * FROM executor_repo").fetchall()
    assert [(r["executor_id"], r["repo_key"], r["local_path"]) for r in er] == [("local", "r1", "/a")]
    conn.execute("UPDATE executor_repo SET manifest_sha='abc'")
    repos.bind(conn, "r1", "local", "/b")
    r = conn.execute("SELECT * FROM executor_repo").fetchone()
    assert r["local_path"] == "/b" and r["manifest_sha"] == ""   # 자리가 바뀌면 다음 탐침이 다시 읽는다
    with pytest.raises(ValueError):
        repos.bind(conn, "없음", "local", "/a")


# ------------------------------------------------------------------ probe

def _claude_json(tmp_path, *trusted_dirs):
    p = tmp_path / "claude.json"
    p.write_text(json.dumps({"projects": {str(d): {"hasTrustDialogAccepted": True}
                                          for d in trusted_dirs}}), encoding="utf-8")
    return str(p)


def test_probe_records_ok_and_error(tmp_path, conn):
    clone = _remote_with_manifest(tmp_path, MINIMAL)
    cj = _claude_json(tmp_path, clone)
    repos.add(conn, "r1", github="o/n", base="develop")
    repos.bind(conn, "r1", "local", str(clone))
    row = repos.probe(conn, "r1", claude_json=cj)
    assert row["manifest_ok"] == 1 and row["manifest_error"] == ""
    assert row["manifest_text"] == MINIMAL and row["trusted"] == 1
    assert row["manifest_sha"] == _git(clone, "rev-parse", "origin/develop").stdout.strip()
    assert row["reported_at"]

    broken = MINIMAL + "\n[submit]\ngate = [\"x\"]\n"
    _push_change(clone, broken)
    row = repos.probe(conn, "r1", claude_json=cj)
    assert row["manifest_ok"] == 0 and row["manifest_error"]
    assert row["manifest_text"] == broken          # 마지막 정상본을 남기지 않는다
    stored = dict(conn.execute("SELECT * FROM executor_repo").fetchone())
    assert stored == row


def test_probe_skips_reread_when_sha_same(tmp_path, conn, monkeypatch):
    clone = _remote_with_manifest(tmp_path, MINIMAL)
    repos.add(conn, "r1", github="o/n", base="develop")
    repos.bind(conn, "r1", "local", str(clone))
    cj = _claude_json(tmp_path)
    assert repos.probe(conn, "r1", claude_json=cj)["trusted"] == 0
    calls = []
    monkeypatch.setattr(repos, "read_manifest", lambda *a: calls.append(a) or ("", "", "x"))
    cj2 = _claude_json(tmp_path, clone)
    row = repos.probe(conn, "r1", claude_json=cj2)
    assert calls == [] and row["manifest_ok"] == 1 and row["trusted"] == 1   # 신뢰만 다시 쟀다


def test_probe_without_path_and_unknown_key(conn):
    repos.add(conn, "r1", github="o/n", base="develop")
    row = repos.probe(conn, "r1")
    assert row["local_path"] == "" and row["manifest_ok"] == 0 and row["manifest_error"]
    with pytest.raises(ValueError):
        repos.probe(conn, "없음")


def test_probe_retries_after_transient_git_show_failure(tmp_path, conn, monkeypatch):
    """sha 는 읽혔는데 `git show` 만 한 번 실패했다 — 그 회차는 막히고(ok=0), base 가 그대로여도
    다음 탐침이 다시 읽어 풀린다. 실패를 sha 와 함께 남기면 base 가 움직일 때까지 막힌 채였다."""
    clone = _remote_with_manifest(tmp_path, MINIMAL)
    repos.add(conn, "r1", github="o/n", base="develop")
    repos.bind(conn, "r1", "local", str(clone))
    cj = _claude_json(tmp_path)
    real_git = repos._git

    def flaky(path, *args, **kw):
        if args and args[0] == "show":
            return 1, "", "fatal: 일시 실패"
        return real_git(path, *args, **kw)

    monkeypatch.setattr(repos, "_git", flaky)
    row = repos.probe(conn, "r1", claude_json=cj)
    assert row["manifest_ok"] == 0 and row["manifest_error"] and not repos.manifest_absent(row)
    monkeypatch.setattr(repos, "_git", real_git)
    row = repos.probe(conn, "r1", claude_json=cj)
    assert row["manifest_ok"] == 1 and row["manifest_error"] == "" and row["manifest_text"] == MINIMAL
    assert row["manifest_sha"] == _git(clone, "rev-parse", "origin/develop").stdout.strip()


def test_probe_missing_manifest_is_no_gate_not_broken(tmp_path, conn):
    """선언 파일이 정말 없으면 깨짐이 아니다(이슈 #20089 작업 5, 결정 20089.2) — 탐침마다 다시 읽고, 명세는 등록된 기준 브랜치로
    게이트 없이 선다. 행은 지금처럼 `manifest_ok=0` 에 「선언 파일이 없다」 글이고 `manifest_absent` 가 가른다."""
    clone = _remote_with_manifest(tmp_path, MINIMAL)
    repos.add(conn, "r1", github="o/n", base="develop", manifest_path=".watchdog/없음.toml")
    repos.bind(conn, "r1", "local", str(clone))
    cj = _claude_json(tmp_path)
    for _ in range(2):
        row = repos.probe(conn, "r1", claude_json=cj)
        assert row["manifest_ok"] == 0 and row["manifest_error"].startswith("선언 파일이 없다")
        er = dict(conn.execute("SELECT * FROM executor_repo").fetchone())
        assert repos.manifest_absent(er)
        spec, why = repos.spec_of(repos.get(conn, "r1"), er, {})
        assert why == "" and spec == {
            "label": "r1", "path": str(clone), "github": "o/n", "base": "develop", "gate": [], "gate_cwd": "",
            "gate_marks": (), "slots": False, "gate_ledger": False, "submit": None, "no_manifest": True}
    assert repos.verdict_line("r1", er) == "r1: 선언 없음 · 게이트 없음 · 신뢰 아니오"
    assert repos.manifest(conn, "r1") is None                       # 선언 작업(jobs·on)은 없다


def test_unreadable_manifest_is_not_absent(tmp_path, conn, monkeypatch):
    """파일은 있는데 `git show` 가 실패했다 — 없는 것으로 읽으면 게이트 없이 머지한다. 「못 읽었다」로 막는다."""
    clone = _remote_with_manifest(tmp_path, MINIMAL)
    real_git = repos._git
    monkeypatch.setattr(repos, "_git", lambda path, *a, **kw: (1, "", "fatal: 일시 실패") if a[:1] == ("show",)
                        else real_git(path, *a, **kw))
    sha, text, err = repos.read_manifest(str(clone), "develop", repos.DEFAULT_MANIFEST)
    assert sha and text == "" and err.startswith("선언 파일을 못 읽었다")
    repo_row, er_row = _rows(MINIMAL, ok=0, err=err)
    assert not repos.manifest_absent(er_row) and repos.spec_of(repo_row, er_row, {})[0] is None


def test_broken_manifest_stays_broken_and_site_override_still_checked():
    repo_row, er_row = _rows("x = = 1", ok=0, err="TOML 오류: x")
    assert not repos.manifest_absent(er_row) and repos.spec_of(repo_row, er_row, {})[0] is None
    repo_row, er_row = _rows("", ok=0, err="선언 파일이 없다: origin/main:.watchdog/repo.toml")
    assert repos.spec_of(repo_row, er_row, {})[0]["gate"] == []
    assert repos.spec_of(repo_row, er_row, {"deploy": {}})[0] is None          # 사이트 설정 덮기 오류는 그대로 막는다
    assert repos.spec_of(dict(repo_row, base=""), er_row, {})[0]["base"] == "main"
    assert not repos.manifest_absent(dict(er_row, local_path=""))


def test_min_manifest_follows_base_and_validates():
    for base in ("main", "trunk"):
        text = repos.min_manifest(base)
        assert repos.validate_manifest(text, base=base)[1] == "" and f'base = "{base}"' in text
    assert repos.MIN_MANIFEST == repos.min_manifest("main") and "bin/test" not in repos.MIN_MANIFEST


# ------------------------------------------------------------------ spec_of

def _rows(text=HOME_MANIFEST, *, base="main", ok=1, err="", path="/w/home", enabled=1,
          label="등록 이름", github="o/home"):
    repo_row = {"key": "k", "label": label, "github": github, "base": base,
                "enabled": enabled, "manifest_path": repos.DEFAULT_MANIFEST}
    er_row = {"executor_id": "local", "repo_key": "k", "local_path": path, "trusted": 1,
              "manifest_sha": "s", "manifest_ok": ok, "manifest_text": text,
              "manifest_error": err}
    return repo_row, er_row


def test_spec_of_shapes():
    repo_row, er_row = _rows()
    over = {"gate": {"remote": {"config": "~/.config/l/c.json", "off": "~/.config/l/off",
                                "sem": "~/.local/state/l/s.lock"}}}
    spec, err = repos.spec_of(repo_row, er_row, over)
    assert err == ""
    assert spec == {
        "label": "claude-home", "path": "/w/home", "github": "o/home", "base": "main",
        "gate": ["bin/claude-test"], "gate_cwd": "tools/watchdog",
        "gate_marks": ("pytest : 실행됨", "hooks : 실행됨", "diff-report : 실행됨",
                       "laptop-run : 실행됨", "plugin-edgesquare : 실행됨",
                       "plugin-personal : 실행됨", "판정 : 초록"),
        "slots": False, "gate_ledger": False,
        "remote": {"client": "tools/laptop-run/bin/laptop-run",
                   "args": ["claude-test", "--priority", "merge", "--wait", "--deadline", "720"]},
        "push": {"how": "direct", "window": False, "after_merge": True},
        "deploy": {"cmd": ["bin/deploy-console"], "cwd": "tools/watchdog", "timeout": 300},
        # [submit] 이 없으면 [gate] 의 명령·cwd·marks 와 timeout 1200 (Task 2)
        "submit": {"cmd": ["bin/claude-test"], "cwd": "tools/watchdog",
                   "marks": ["pytest : 실행됨", "hooks : 실행됨", "diff-report : 실행됨",
                             "laptop-run : 실행됨", "plugin-edgesquare : 실행됨",
                             "plugin-personal : 실행됨", "판정 : 초록"],
                   "timeout": 1200},
    }
    # 옛 자리 셋(config·off·sem)은 받기만 하고 명세에 싣지 않는다(판 6) — 덮기 없음과 같다
    spec, _ = repos.spec_of(repo_row, er_row, {})
    assert spec["remote"] == {"client": "tools/laptop-run/bin/laptop-run",
                              "args": ["claude-test", "--priority", "merge", "--wait",
                                       "--deadline", "720"]}
    # 문자열이 아닌 옛 자리 값은 여전히 칸 밖이다(받는 모양은 그대로)
    bad, err = repos.spec_of(repo_row, er_row, {"gate": {"remote": {"sem": 1}}})
    assert bad is None and err.startswith("덮기 칸 밖")
    # 꺼짐
    assert repos.spec_of(*_rows(enabled=0), {}) == (None, "꺼진 저장소")
    # 경로 없음
    spec, err = repos.spec_of(repo_row, None, {})
    assert spec is None and "경로가 없다" in err
    spec, err = repos.spec_of(*_rows(path=""), {})
    assert spec is None and "watchdog repo bind" in err
    # 선언 오류
    spec, err = repos.spec_of(*_rows(ok=0, err="TOML 오류: x"), {})
    assert (spec, err) == (None, "선언 오류: TOML 오류: x")
    # how="none" → push 키 없음, 선언 label 없음 → 등록 label, deploy 없음 → 키 없음
    text = MINIMAL.replace('base = "develop"', 'base = "main"') + '[push]\nhow = "none"\n'
    spec, err = repos.spec_of(*_rows(text), {})
    assert err == "" and "push" not in spec and "deploy" not in spec and "remote" not in spec
    assert spec["label"] == "등록 이름" and spec["gate_marks"] == ()
    # batch push 는 job 을 싣는다, deploy 의 빠진 키는 넣지 않는다
    text = (MINIMAL.replace('base = "develop"', 'base = "main"')
            + '[push]\nhow = "batch"\njob = "j"\nwindow = true\n[deploy]\ncmd = ["d"]\n')
    spec, err = repos.spec_of(*_rows(text), {})
    assert spec["push"] == {"how": "batch", "window": True, "job": "j"}
    assert spec["deploy"] == {"cmd": ["d"]}
    # 덮기 칸 밖
    for bad in ({"gate": {"cmd": ["x"]}}, {"path": "/x"},
                {"gate": {"remote": {"client": "x"}}}, {"gate": {"remote": {"args": []}}}):
        spec, err = repos.spec_of(repo_row, er_row, bad)
        assert spec is None and err.startswith("덮기 칸 밖"), bad


def test_spec_of_does_not_leak_jobs_or_code():
    spec, err = repos.spec_of(*_rows(EDGE_MANIFEST, base="develop"), {})
    assert err == ""
    assert not {"code", "jobs", "on"} & set(spec)
    assert spec["push"] == {"how": "batch", "window": True, "job": "edge-push"}


def test_manifest_reads_stored_copy(tmp_path, conn):
    """`repos.manifest` 는 탐침하지 않고 저장된 사본을 지금 규칙으로 검증한다 — 꺼짐·경로 없음·선언 오류면 None."""
    clone = _remote_with_manifest(tmp_path, MINIMAL + '[[jobs]]\nkey = "jj"\naction = "command"\nrun = ["x"]\n')
    repos.add(conn, "r1", github="o/n", base="develop")
    assert repos.manifest(conn, "r1") is None                       # 경로 없음
    assert repos.manifest(conn, "nope") is None                     # 모르는 키
    repos.bind(conn, "r1", "local", str(clone))
    assert repos.manifest(conn, "r1") is None                       # 아직 탐침 전(선언 사본 없음)
    repos.probe(conn, "r1", claude_json=_claude_json(tmp_path))
    m = repos.manifest(conn, "r1")
    assert [j["key"] for j in m["jobs"]] == ["jj"]
    assert repos.manifest(conn, "r1", "other") is None              # 다른 실행기는 경로가 없다
    repos.set_enabled(conn, "r1", False)
    assert repos.manifest(conn, "r1") is None                       # 꺼짐
    repos.set_enabled(conn, "r1", True)
    _push_change(clone, MINIMAL + "\n[submit]\ngate = [\"x\"]\n")
    assert repos.manifest(conn, "r1") is not None                   # 탐침 전에는 저장된 사본 그대로
    repos.probe(conn, "r1", claude_json=_claude_json(tmp_path))
    assert repos.manifest(conn, "r1") is None                       # 선언 오류


def test_broken_manifest_blocks_only_that_repo(tmp_path, conn):
    good = _remote_with_manifest(tmp_path, MINIMAL, name="good")
    bad = _remote_with_manifest(tmp_path, MINIMAL + "\n[submit]\ngate=['x']\n", name="bad")
    repos.add(conn, "good", github="o/g", base="develop")
    repos.add(conn, "bad", github="o/b", base="develop")
    repos.bind(conn, "good", "local", str(good))
    repos.bind(conn, "bad", "local", str(bad))
    cj = _claude_json(tmp_path)
    for k in ("good", "bad"):
        repos.probe(conn, k, claude_json=cj)
    results = {}
    for r in repos.rows(conn):
        er = conn.execute("SELECT * FROM executor_repo WHERE repo_key=?", (r["key"],)).fetchone()
        results[r["key"]] = repos.spec_of(r, dict(er), {})
    assert results["good"][1] == "" and results["good"][0]["gate"] == ["bin/t"]
    assert results["bad"][0] is None and results["bad"][1].startswith("선언 오류")


# ------------------------------------------------------------------ trusted

def test_trusted_rules(tmp_path):
    outer = tmp_path / "outer"
    gitroot = outer / "proj"
    sub = gitroot / "a" / "b"
    sub.mkdir(parents=True)
    (gitroot / ".git").mkdir()
    plain = tmp_path / "plain" / "x"
    plain.mkdir(parents=True)

    # 조상 신뢰 상속 — git 루트를 신뢰하면 그 아래가 신뢰된다
    assert repos.trusted(str(sub), _claude_json(tmp_path, gitroot)) is True
    # git 루트 위의 신뢰는 안 먹힌다
    assert repos.trusted(str(sub), _claude_json(tmp_path, outer)) is False
    # git 밖이면 끝까지 오른다
    assert repos.trusted(str(plain), _claude_json(tmp_path, tmp_path / "plain")) is True
    # hasTrustDialogAccepted 는 True 여야 한다
    cj = tmp_path / "cj-false.json"
    cj.write_text(json.dumps({"projects": {str(gitroot): {"hasTrustDialogAccepted": "yes"}}}))
    assert repos.trusted(str(sub), str(cj)) is False
    # 파일이 없거나 깨져도 예외 없이 False
    assert repos.trusted(str(sub), str(tmp_path / "없음.json")) is False
    (tmp_path / "broken.json").write_text("{")
    assert repos.trusted(str(sub), str(tmp_path / "broken.json")) is False

    # realpath 갈래 — 심링크 자리는 진짜 자리의 신뢰로도, 심링크 자리의 신뢰로도 통한다
    link = tmp_path / "link"
    link.symlink_to(gitroot, target_is_directory=True)
    assert repos.trusted(str(link / "a"), _claude_json(tmp_path, gitroot)) is True
    assert repos.trusted(str(link), _claude_json(tmp_path, link)) is True
    assert repos.trusted(str(link), _claude_json(tmp_path, tmp_path / "elsewhere")) is False



# ------------------------------------------------------------------ 저장소의 집(이슈 #20676)

def test_home_is_empty_for_the_console_pc_and_only_a_known_pc_can_be_one(conn):
    repos.add(conn, "edge", github="o/edge", base="develop")
    for name, ssh in (("desk", "local"), ("lab", "me@lab")):
        conn.execute("INSERT INTO pc (name, ssh, created, updated) VALUES (?, ?, 't', 't')", (name, ssh))
    assert repos.get(conn, "edge")["home"] == ""
    assert repos.set_home(conn, "edge", " lab ") == "lab" and repos.get(conn, "edge")["home"] == "lab"
    assert repos.set_home(conn, "edge", "desk") == "" and repos.get(conn, "edge")["home"] == ""
    repos.set_home(conn, "edge", "lab")
    assert repos.set_home(conn, "edge", "") == "" and repos.get(conn, "edge")["home"] == ""
    for key, pc in (("edge", "nope"), ("없음", "lab")):
        with pytest.raises(ValueError):
            repos.set_home(conn, key, pc)
    assert repos.get(conn, "edge")["home"] == ""


def test_the_spec_says_home_only_when_a_worker_has_it():
    row, er = _rows()
    for er in (er, {**er, "manifest_ok": 0, "manifest_text": "", "manifest_error": repos.ABSENT + ": x"}):
        plain, why = repos.spec_of({k: v for k, v in dict(row).items() if k != "home"}, er, {})
        assert plain and not why and "home" not in plain
        assert repos.spec_of({**row, "home": ""}, er, {}) == (plain, "")
        assert repos.spec_of({**row, "home": "lab"}, er, {}) == ({**plain, "home": "lab"}, "")



# ------------------------------------------------------------------ 머지 안 받음(이슈 #1165 A6)

def test_redirect_keeps_jobs_and_browse(conn):
    """「머지 안 받음」은 머지 요청만 막는다 — 등록 행은 켜진 채이고, 경로·열람·잡이 읽는 자리(켜진 행 목록,
    세션 자리)는 그대로다(spec 2026-10-16-team-migration 6.1 의 4단계)."""
    repos.add(conn, "edge", github="o/edge", base="develop")
    repos.bind(conn, "edge", "local", "/w/edge")
    before = (repos.rows(conn, enabled_only=True), repos.launch_cwd(conn))
    repos.set_merge_redirect(conn, "edge", "https://team.example/watchdog")
    assert repos.merge_redirect(conn, "edge") == "https://team.example/watchdog"
    after = repos.rows(conn, enabled_only=True)
    assert [r["key"] for r in after] == [r["key"] for r in before[0]] == ["edge"]
    assert after[0]["enabled"] == 1
    assert repos.launch_cwd(conn) == before[1]
    # 열람(`show`)도 그대로 서고, 응답에 그 값이 실린다.
    code, obj = repos.handle_api("show", {"key": ["edge"]})
    assert code == 200 and obj["repo"]["merge_redirect"] == "https://team.example/watchdog"


def test_redirect_value_rules(conn):
    repos.add(conn, "edge", github="o/edge", base="develop")
    assert repos.merge_redirect(conn, "edge") == ""
    assert repos.merge_redirect(conn, "없음") == ""
    for bad in ("javascript:alert(1)", "team.example", "https://a b", "ftp://x"):
        with pytest.raises(ValueError):
            repos.set_merge_redirect(conn, "edge", bad)
    with pytest.raises(ValueError):
        repos.set_merge_redirect(conn, "없음", "https://team.example/")
    repos.set_merge_redirect(conn, "edge", "https://team.example/")
    repos.set_merge_redirect(conn, "edge", "")          # 비우기 = 받기로 되돌린다
    assert repos.merge_redirect(conn, "edge") == ""


# ------------------------------------------------------------------ #1527 gate.ledger · gate.remote.local_share

REMOTE_TAIL = '[gate.remote]\nclient = "bin/r"\nargs = ["x"]\n'


def test_gate_ledger_key_accepted():
    text = MINIMAL.replace('cmd = ["bin/t"]', 'cmd = ["bin/t"]\nledger = true')
    m, err = repos.validate_manifest(text, base="develop")
    assert err == "" and m["gate"]["ledger"] is True
    spec, err = repos.spec_of(*_rows(text, base="develop"), {})
    assert err == "" and spec["gate_ledger"] is True


@pytest.mark.parametrize("bad", ['"true"', "1", "0", "[true]"])
def test_gate_ledger_must_be_bool(bad):
    text = MINIMAL.replace('cmd = ["bin/t"]', f'cmd = ["bin/t"]\nledger = {bad}')
    m, err = repos.validate_manifest(text, base="develop")
    assert m is None and "형식 오류: gate.ledger" in err, err


def test_gate_bundle_into_spec():
    """`[gate] bundle`(이슈 #20701) — 선언이 없으면 명세에 칸이 없어 거짓으로 읽힌다."""
    for line, want in (("bundle = true", True), ("bundle = false", False)):
        text = MINIMAL.replace('cmd = ["bin/t"]', f'cmd = ["bin/t"]\n{line}')
        spec, err = repos.spec_of(*_rows(text, base="develop"), {})
        assert err == "" and spec["gate_bundle"] is want
    assert not repos.spec_of(*_rows(MINIMAL, base="develop"), {})[0].get("gate_bundle")


@pytest.mark.parametrize("bad", ['"true"', "1", "0", "[true]"])
def test_gate_bundle_must_be_bool(bad):
    text = MINIMAL.replace('cmd = ["bin/t"]', f'cmd = ["bin/t"]\nbundle = {bad}')
    m, err = repos.validate_manifest(text, base="develop")
    assert m is None and "형식 오류: gate.bundle" in err, err


def test_gate_ledger_default_false():
    spec, err = repos.spec_of(*_rows(MINIMAL, base="develop"), {})
    assert err == "" and spec["gate_ledger"] is False
    text = MINIMAL.replace('cmd = ["bin/t"]', 'cmd = ["bin/t"]\nledger = false')
    spec, err = repos.spec_of(*_rows(text, base="develop"), {})
    assert err == "" and spec["gate_ledger"] is False


def test_remote_local_share_accepted():
    text = MINIMAL + REMOTE_TAIL + "local_share = 1560\n"
    m, err = repos.validate_manifest(text, base="develop")
    assert err == "" and m["gate"]["remote"]["local_share"] == 1560
    spec, err = repos.spec_of(*_rows(text, base="develop"), {})
    assert err == "" and spec["remote"]["local_share"] == 1560
    # 선언하지 않으면 키가 없다
    spec, err = repos.spec_of(*_rows(MINIMAL + REMOTE_TAIL, base="develop"), {})
    assert err == "" and "local_share" not in spec["remote"]


@pytest.mark.parametrize("bad", ["0", "-1", "true", '"1560"', "1.5"])
def test_remote_local_share_must_be_positive_int(bad):
    text = MINIMAL + REMOTE_TAIL + f"local_share = {bad}\n"
    m, err = repos.validate_manifest(text, base="develop")
    assert m is None and "형식 오류: gate.remote.local_share" in err, err


# ------------------------------------------------------------------ #2285 gate.skip_check

SKIP_TAIL = ('[gate.skip_check]\ncmd = ["bin/claude-test", "--only", "pubgate"]\ncwd = "tools/watchdog"\n'
             'marks = ["pubgate : 실행됨", "판정 : 초록"]\n')


def test_gate_skip_check_accepted_into_spec():
    text = MINIMAL + SKIP_TAIL + "timeout = 120\n"
    m, err = repos.validate_manifest(text, base="develop")
    assert err == "" and m["gate"]["skip_check"]["timeout"] == 120
    spec, err = repos.spec_of(*_rows(text, base="develop"), {})
    assert err == "" and spec["skip_check"] == {
        "cmd": ["bin/claude-test", "--only", "pubgate"], "cwd": "tools/watchdog",
        "marks": ("pubgate : 실행됨", "판정 : 초록"), "timeout": 120}


def test_gate_skip_check_defaults_and_absence():
    """cwd·timeout 은 기본값(""·300), 선언하지 않으면 명세에 키가 없다 — 생략 갈래는 종전대로 점검 없이 머지한다."""
    text = MINIMAL + '[gate.skip_check]\ncmd = ["c"]\nmarks = ["m"]\n'
    spec, err = repos.spec_of(*_rows(text, base="develop"), {})
    assert err == "" and spec["skip_check"] == {"cmd": ["c"], "cwd": "", "marks": ("m",), "timeout": 300}
    spec, err = repos.spec_of(*_rows(MINIMAL, base="develop"), {})
    assert err == "" and "skip_check" not in spec


@pytest.mark.parametrize("body,where", [
    ('marks = ["m"]\n', "필수 키 없음"),                                   # cmd 없음
    ('cmd = ["c"]\n', "필수 키 없음"),                                     # marks 없음 — 종료코드만 믿지 않는다
    ('cmd = []\nmarks = ["m"]\n', "gate.skip_check.cmd"),
    ('cmd = "c"\nmarks = ["m"]\n', "gate.skip_check.cmd"),
    ('cmd = ["c"]\nmarks = []\n', "gate.skip_check.marks"),
    ('cmd = ["c"]\nmarks = [1]\n', "gate.skip_check.marks"),
    ('cmd = ["c"]\nmarks = ["m"]\ncwd = 1\n', "gate.skip_check.cwd"),
    ('cmd = ["c"]\nmarks = ["m"]\ntimeout = 0\n', "gate.skip_check.timeout"),
    ('cmd = ["c"]\nmarks = ["m"]\ntimeout = "300"\n', "gate.skip_check.timeout"),
    ('cmd = ["c"]\nmarks = ["m"]\nfoo = 1\n', "schema 밖 키: gate.skip_check.foo"),
])
def test_gate_skip_check_rejects_bad_shapes(body, where):
    m, err = repos.validate_manifest(MINIMAL + "[gate.skip_check]\n" + body, base="develop")
    assert m is None and where in err, err


def test_gate_skip_check_must_be_a_table():
    text = MINIMAL.replace('cmd = ["bin/t"]', 'cmd = ["bin/t"]\nskip_check = "x"')
    m, err = repos.validate_manifest(text, base="develop")
    assert m is None and "gate.skip_check" in err, err


# ------------------------------------------------------------------ #20114 merge.hold_paths

def test_merge_hold_paths_into_spec_and_absence():
    text = MINIMAL + '[merge]\nhold_paths = ["projects/**/*.jsonl"]\n'
    spec, err = repos.spec_of(*_rows(text, base="develop"), {})
    assert err == "" and spec["hold_paths"] == ("projects/**/*.jsonl",)
    for tail in ("", "[merge]\n", "[merge]\nhold_paths = []\n"):
        spec, err = repos.spec_of(*_rows(MINIMAL + tail, base="develop"), {})
        assert err == "" and "hold_paths" not in spec


@pytest.mark.parametrize("body,where", [
    ('hold_paths = "projects"\n', "merge.hold_paths"),
    ('hold_paths = [1]\n', "merge.hold_paths"),
    ('hold_paths = ["a", " "]\n', "merge.hold_paths"),                     # 빈 글은 모든 경로에 맞는다
    ('hold = ["a"]\n', "schema 밖 키: merge.hold"),
])
def test_merge_hold_paths_rejects_bad_shapes(body, where):
    m, err = repos.validate_manifest(MINIMAL + "[merge]\n" + body, base="develop")
    assert m is None and where in err, err


# ------------------------------------------------------------------ #20292 [proof] widths

def test_proof_widths_section_is_accepted():
    """결과 리포트 증거 도구가 읽는 절(diff-report/proof.py repo_widths) — 머지 큐가 모르는 절로 거절하면 안 된다."""
    m, err = repos.validate_manifest(MINIMAL + "[proof]\nwidths = [1280, 390]\n", base="develop")
    assert err == "" and m["proof"]["widths"] == [1280, 390]


@pytest.mark.parametrize("body,where", [
    ('widths = []\n', "proof.widths"),
    ('widths = [0]\n', "proof.widths"),
    ('widths = ["390"]\n', "proof.widths"),
    ('widths = [true]\n', "proof.widths"),
    ('', "필수 키 없음: proof.widths"),
    ('widths = [390]\nfoo = 1\n', "schema 밖 키: proof.foo"),
])
def test_proof_widths_rejects_bad_shapes(body, where):
    m, err = repos.validate_manifest(MINIMAL + "[proof]\n" + body, base="develop")
    assert m is None and where in err, err


# ------------------------------------------------------------------ #20121 gate.quick

# 설계서(specs/2026-12-08-main-full-check-20121-design.md) 1절의 예 그대로
QUICK_MANIFEST = r'''schema = 1
[repo]
base = "develop"
[gate]
cmd = ["bin/claude-test"]
all = ["bin/claude-test", "--no-stop"]     # 짧은 점검이 져도 끝까지 도는 명령
rerun = ["bin/claude-test", "--rerun"]     # 진 시험만 다시 도는 명령

[gate.quick]
cmd = ["bin/claude-test", "--only", "precheck"]
marks = ["pubgate : 실행됨", "짧은점검 : 실행됨", "판정 : 초록"]
timeout = 600
full_paths = ["merge_worker.py", "repos.py", "maincheck.py", ".watchdog/**", "bin/claude-test", "bin/main-check",
              "bin/deploy-console", "bin/units", "systemd/**"]
full_grep = '(CREATE|ALTER|DROP) +(TABLE|INDEX|TRIGGER|UNIQUE)|^ *\("[a-z_]+", *"(TEXT|INTEGER|REAL|BLOB)\b'
'''
QUICK_TAIL = ('all = ["bin/t", "--all"]\nrerun = ["bin/t", "--rerun"]\n[gate.quick]\ncmd = ["bin/t", "-q"]\nmarks = ["m"]\n'
              'timeout = 60\nfull_paths = ["a.py"]\nfull_grep = "X"\n')


def test_gate_quick_example_into_spec():
    spec, err = repos.spec_of(*_rows(QUICK_MANIFEST, base="develop"), {})
    assert err == ""
    assert spec["gate"] == ["bin/claude-test"]
    assert spec["gate_all"] == ["bin/claude-test", "--no-stop"] and spec["gate_rerun"] == ["bin/claude-test", "--rerun"]
    assert spec["quick"] == {
        "cmd": ["bin/claude-test", "--only", "precheck"],
        "marks": ("pubgate : 실행됨", "짧은점검 : 실행됨", "판정 : 초록"), "timeout": 600,
        "full_paths": ("merge_worker.py", "repos.py", "maincheck.py", ".watchdog/**", "bin/claude-test", "bin/main-check",
                       "bin/deploy-console", "bin/units", "systemd/**"),
        "full_grep": r'(CREATE|ALTER|DROP) +(TABLE|INDEX|TRIGGER|UNIQUE)|^ *\("[a-z_]+", *"(TEXT|INTEGER|REAL|BLOB)\b'}


def test_spec_without_quick_has_no_new_keys():
    spec, err = repos.spec_of(*_rows(MINIMAL, base="develop"), {})
    assert err == "" and set(spec) == {"label", "path", "github", "base", "gate", "gate_cwd", "gate_marks", "slots",
                                       "gate_ledger", "submit"}


@pytest.mark.parametrize("old,new,where", [
    *[(line, "", f"필수 키 없음: gate.quick.{line.split(' ')[0]}") for line in QUICK_TAIL.splitlines(True)[3:]],
    ('all = ["bin/t", "--all"]\n', "", "필수 키 없음: gate.all"),
    ('rerun = ["bin/t", "--rerun"]\n', "", "필수 키 없음: gate.rerun"),
    ('all = ["bin/t", "--all"]', "all = []", "형식 오류: gate.all"),
    ('all = ["bin/t", "--all"]', 'all = "bin/t"', "형식 오류: gate.all"),
    ('rerun = ["bin/t", "--rerun"]', "rerun = [1]", "형식 오류: gate.rerun"),
    ('cmd = ["bin/t", "-q"]', "cmd = []", "형식 오류: gate.quick.cmd"),
    ('marks = ["m"]', "marks = []", "형식 오류: gate.quick.marks"),
    ("timeout = 60", "timeout = 0", "형식 오류: gate.quick.timeout"),
    ("timeout = 60", "timeout = true", "형식 오류: gate.quick.timeout"),
    ('full_paths = ["a.py"]', "full_paths = []", "형식 오류: gate.quick.full_paths"),
    ('full_paths = ["a.py"]', 'full_paths = ["a.py", " "]', "형식 오류: gate.quick.full_paths"),     # 빈 글은 모든 경로에 맞는다
    ('full_grep = "X"', 'full_grep = ""', "형식 오류: gate.quick.full_grep"),                       # git 이 빈 -G 를 거절한다
    ('full_grep = "X"', 'full_grep = ["X"]', "형식 오류: gate.quick.full_grep"),
    ('full_grep = "X"', 'full_grep = "X"\ncwd = "a"', "schema 밖 키: gate.quick.cwd"),
])
def test_gate_quick_rejects_bad_shapes(old, new, where):
    assert old in QUICK_TAIL
    assert repos.validate_manifest(MINIMAL + QUICK_TAIL, base="develop")[1] == ""
    m, err = repos.validate_manifest(MINIMAL + QUICK_TAIL.replace(old, new), base="develop")
    assert m is None and where in err, err


@pytest.mark.parametrize("head,tail,other", [
    ("", '[gate.skip_check]\ncmd = ["c"]\nmarks = ["m"]\n', "skip_check"),
    ("ledger = true\n", "", "ledger"),
    ("bundle = true\n", "", "bundle"),       # 짧은 점검으로 머지하면 묶을 게이트가 없다(이슈 #20701)
])
def test_gate_quick_does_not_mix(head, tail, other):
    """짧은 점검으로 머지하는 저장소는 게이트를 건너뛰지도, 기록으로 갈음하지도, 원격에 맡기지도 않는다."""
    m, err = repos.validate_manifest(MINIMAL + head + QUICK_TAIL + tail, base="develop")
    assert m is None and "gate.quick" in err and f"gate.{other}" in err, err


PCRUN_TAIL = ('[pcrun.kinds.claude-test]\ncmd = ["bin/claude-test", "--here"]\nmem_mb = 6144\n'
              'needs = ["python>=3.11", "pytest", "xdist"]\nsync = ["personal_plugins", "pubgate_names"]\n'
              'env = { WATCHDOG_PERSONAL_SRC = "sync:personal_plugins", JAVA_HOME = "site:java_home" }\n')


def test_gate_quick_and_remote_mix_now():
    tail = '[gate.remote]\nclient = "bin/pc-run"\nargs = ["claude-test", "--priority", "merge"]\n'
    m, err = repos.validate_manifest(MINIMAL + QUICK_TAIL + tail, base="develop")
    assert err == "" and m["gate"]["remote"]["client"] == "bin/pc-run"


@pytest.mark.parametrize("extra,ok", [
    ('all_kind = "claude-test"\n', True), ('all_kind = "nope"\n', False), ('all_kind = 3\n', False)])
def test_gate_all_kind_names_a_declared_kind(extra, ok):
    head = MINIMAL.replace("[gate]\n", '[gate]\nall = ["bin/t", "--all"]\nrerun = ["bin/t", "--rerun"]\n' + extra)
    m, err = repos.validate_manifest(head + PCRUN_TAIL, base="develop")
    assert (err == "") is ok and (ok or "gate.all_kind" in err), err


def test_pcrun_kinds_into_spec():
    spec, err = repos.spec_of(*_rows(MINIMAL + PCRUN_TAIL, base="develop"), {})
    assert err == ""
    k = spec["pcrun"]["kinds"]["claude-test"]
    assert k == {"cmd": ["bin/claude-test", "--here"], "mem_mb": 6144, "needs": ("python>=3.11", "pytest", "xdist"),
                 "sync": ("personal_plugins", "pubgate_names"),
                 "env": {"WATCHDOG_PERSONAL_SRC": "sync:personal_plugins", "JAVA_HOME": "site:java_home"},
                 "results": False, "tower": True, "here_lock": "", "here_cmd": [], "usage": ""}
    assert "pcrun" not in repos.spec_of(*_rows(MINIMAL, base="develop"), {})[0]


@pytest.mark.parametrize("old,new,where", [
    ('mem_mb = 6144', 'mem_mb = 100', "형식 오류: pcrun.kinds.claude-test.mem_mb"),
    ('mem_mb = 6144\n', '', "필수 키 없음: pcrun.kinds.claude-test.mem_mb"),
    ('cmd = ["bin/claude-test", "--here"]', 'cmd = ["/usr/bin/x"]', "형식 오류: pcrun.kinds.claude-test.cmd"),
    ('cmd = ["bin/claude-test", "--here"]', 'cmd = ["../x"]', "형식 오류: pcrun.kinds.claude-test.cmd"),
    ('cmd = ["bin/claude-test", "--here"]', 'cmd = []', "형식 오류: pcrun.kinds.claude-test.cmd"),
    ('"pytest"', '"py test"', "형식 오류: pcrun.kinds.claude-test.needs"),
    ('"pytest"', '"node>=22"', "형식 오류: pcrun.kinds.claude-test.needs"),
    ('mem_mb = 6144', 'mem_mb = 6144\nresults = "yes"', "형식 오류: pcrun.kinds.claude-test.results"),
    ('"pubgate_names"]', '"Bad-Name"]', "형식 오류: pcrun.kinds.claude-test.sync"),
    ('"site:java_home"', '"/opt/jdk"', "형식 오류: pcrun.kinds.claude-test.env"),
    ('"sync:personal_plugins"', '"sync:other"', "형식 오류: pcrun.kinds.claude-test.env"),
    ('mem_mb = 6144', 'mem_mb = 6144\nfoo = 1', "schema 밖 키: pcrun.kinds.claude-test.foo"),
    ('[pcrun.kinds.claude-test]', '[pcrun.kinds."Bad"]', "형식 오류: pcrun.kinds"),
])
def test_pcrun_kinds_reject_bad_shapes(old, new, where):
    assert old in PCRUN_TAIL
    m, err = repos.validate_manifest(MINIMAL + PCRUN_TAIL.replace(old, new), base="develop")
    assert m is None and where in err, err


def test_pcrun_tower_and_here_lock_into_spec():
    tail = PCRUN_TAIL + 'tower = false\nhere_lock = "esq-session"\n'
    spec, err = repos.spec_of(*_rows(MINIMAL + tail, base="develop"), {})
    k = spec["pcrun"]["kinds"]["claude-test"]
    assert err == "" and k["tower"] is False and k["here_lock"] == "esq-session"


@pytest.mark.parametrize("extra,ok", [
    ('tower = true\n', True), ('tower = false\n', True), ('tower = "no"\n', False), ('tower = 0\n', False),
    ('here_lock = "esq-session"\n', True), ('here_lock = "A_b-1"\n', True), ('here_lock = ""\n', False),
    ('here_lock = "a/b"\n', False), ('here_lock = "../x"\n', False), ('here_lock = "' + "a" * 33 + '"\n', False),
    ('here_lock = 3\n', False)])
def test_pcrun_tower_and_here_lock_shapes(extra, ok):
    m, err = repos.validate_manifest(MINIMAL + PCRUN_TAIL + extra, base="develop")
    assert (m is not None) is ok and (ok or "형식 오류: pcrun.kinds.claude-test." in err), err


@pytest.mark.parametrize("extra,ok", [
    ('here_cmd = ["bin/x", "--all"]\n', True), ('here_cmd = []\n', True), ('here_cmd = "bin/x"\n', False),
    ('here_cmd = [""]\n', False), ('here_cmd = ["bin/x", 3]\n', False),
    ('here_cmd = ["/usr/bin/x"]\n', False), ('here_cmd = ["../x"]\n', False), ('here_cmd = ["bin/../../x"]\n', False),
    ('here_cmd = ["bin/x", "../y"]\n', True)])
def test_pcrun_here_cmd_shapes(extra, ok):
    """`here_cmd`(이슈 #20701) — 이 머신에서 도는 몫의 명령."""
    m, err = repos.validate_manifest(MINIMAL + PCRUN_TAIL + extra, base="develop")
    assert (m is not None) is ok and (ok or "형식 오류: pcrun.kinds.claude-test.here_cmd" in err), err
    if ok:
        spec = repos.spec_of(*_rows(MINIMAL + PCRUN_TAIL + extra, base="develop"), {})[0]
        assert spec["pcrun"]["kinds"]["claude-test"]["here_cmd"] == m["pcrun"]["kinds"]["claude-test"]["here_cmd"]


@pytest.mark.parametrize("need,ok", [("java>=17.0", True), ("java>=8.0", True), ("java>=17", False), ("java>=", False),
                                     ("jdk>=17.0", False), ("java", True)])
def test_pcrun_needs_accept_the_java_word(need, ok):
    m, err = repos.validate_manifest(MINIMAL + PCRUN_TAIL.replace('"pytest"', f'"{need}"'), base="develop")
    assert (m is not None) is ok, err
    if not ok:
        assert "python·node·playwright·java>=M.N" in err


def test_pcrun_usage_is_a_one_line_string_into_spec():
    spec, err = repos.spec_of(*_rows(MINIMAL + PCRUN_TAIL + 'usage = "--harness x.mjs [--seed y]"\n', base="develop"), {})
    assert err == "" and spec["pcrun"]["kinds"]["claude-test"]["usage"] == "--harness x.mjs [--seed y]"
    for bad in ('usage = 3\n', 'usage = ""\n', 'usage = "a\\nb"\n', 'usage = "' + "x" * 301 + '"\n'):
        m, err = repos.validate_manifest(MINIMAL + PCRUN_TAIL + bad, base="develop")
        assert m is None and "형식 오류: pcrun.kinds.claude-test.usage" in err, (bad, err)


def test_pcrun_live_kind_shape_passes():
    tail = ('[pcrun.kinds.live]\ncmd = ["tests/live/pc_live.py"]\nmem_mb = 4096\n'
            'needs = ["python>=3.11", "node>=22.0", "playwright>=1.59", "playwright-chromium", "openssl"]\nresults = true\n')
    m, err = repos.validate_manifest(MINIMAL + tail, base="develop")
    assert err == "" and m["pcrun"]["kinds"]["live"]["results"] is True


def test_gate_all_and_rerun_stand_alone():
    """짧은 점검 없이 `all`·`rerun` 만 선언해도 된다 — main 전체 시험이 쓴다."""
    spec, err = repos.spec_of(*_rows(MINIMAL + 'all = ["x"]\nrerun = ["y"]\n', base="develop"), {})
    assert err == "" and (spec["gate_all"], spec["gate_rerun"]) == (["x"], ["y"]) and "quick" not in spec


# ------------------------------------------------------------------ GitHub 아닌 origin(이슈 #20089 작업 2)

@pytest.mark.parametrize("url, want", [
    # GitHub 는 지금 그대로 `소유자/이름`(대소문자 그대로) — 별칭 scp 꼴도 GitHub 다(#1267 T4)
    ("git@github.com:Org/Name.git", "Org/Name"), ("https://github.com/Org/Name", "Org/Name"),
    ("ssh://git@github.com/Org/Name.git", "Org/Name"), ("git@github-team:Org/Name.git", "Org/Name"),
    # 원격 호스트 — 꼴이 달라도 호스트+경로가 같으면 같은 글이다
    ("git@gitlab.example.com:o/n.git", "//gitlab.example.com/o/n"), ("https://gitlab.example.com/o/n.git", "//gitlab.example.com/o/n"),
    ("ssh://git@gitlab.example.com/o/n.git/", "//gitlab.example.com/o/n"), ("https://token@example.com/o/n", "//example.com/o/n"),
    ("ssh://server/srv/git/app.git", "//server/srv/git/app"), ("server.lan:/srv/git/app.git", "//server.lan/srv/git/app"),
    ("ssh://git@host:2222/o/n.git", "//host:2222/o/n"), ("myserver:app.git", "//myserver/app"),
    # 이 PC 의 맨 저장소 — 절대 경로
    ("/srv/me/remote/app.git", "/srv/me/remote/app"), ("file:///srv/me/remote/app.git", "/srv/me/remote/app"),
    ("/srv/me/remote/app/.git", "/srv/me/remote/app"), ("/srv/me/remote/app/", "/srv/me/remote/app"),
])
def test_origin_id_forms(url, want):
    assert repos.origin_id(url) == want
    assert repos.is_github(want) is ("/" not in want[:1])
    if not repos.is_github(want):
        assert repos.origin_id(want) == want                               # 적힌 글을 다시 넣어도 같다


def test_origin_id_relative_and_unknown():
    assert repos.origin_id("../remote/app.git", "/srv/me/git/app") == "/srv/me/git/remote/app"
    for url in ("", "   ", "../remote/app.git", "C:/x/y.git"):
        assert repos.origin_id(url) == "", url


def test_is_github_is_the_slug_gate():
    """GitHub 이름을 전제하는 소비자(커밋 링크 등)가 거르는 잣대는 `tracker.GH_SLUG_RE` 하나다 — 경로·호스트 꼴은 늘 밖이다."""
    assert repos.is_github("Org/Name") and not repos.is_github("")
    for ident in ("//gitlab.example.com/o/n", "/srv/me/remote/app", "//server/app"):
        assert not repos.is_github(ident) and not tracker.GH_SLUG_RE.match(ident)


def test_by_origin_matches_non_github(conn):
    repos.add(conn, "app", github="/srv/me/remote/app", base="main")
    repos.add(conn, "lab", github="//gitlab.example.com/O/N", base="main")
    assert repos.by_origin(conn, "/srv/me/remote/app.git")[0]["key"] == "app"
    assert repos.by_origin(conn, "https://gitlab.example.com/o/n.git")[0]["key"] == "lab"
    assert repos.by_origin(conn, "git@gitlab.example.com:o/other.git")[0] is None


# ------------------------------------------------------------------ GitHub 판별 양쪽 새는 곳(이슈 #20089 리뷰 반영)

def _resolver(table):
    """ssh 별칭 → `ssh -G` 의 hostname 대역(ssh 를 띄우지 않는다). 표에 없으면 별칭 그대로(`ssh -G` 의 실제 동작)."""
    return lambda alias: table.get(alias, alias)


GH_TABLE = {"github-team": "github.com", "gh-www": "www.github.com"}


@pytest.mark.parametrize("url", [
    # 지금 있던 GitHub 꼴 — 결과가 그대로여야 한다
    "git@github.com:Org/Name.git", "https://github.com/Org/Name", "https://github.com/Org/Name.git",
    "ssh://git@github.com/Org/Name.git", "https://github.com/Org/Name.git/", "http://github.com/Org/Name",
    # 별칭이 github.com 으로 풀리면 GitHub(#1267 T4)
    "git@github-team:Org/Name.git", "github-team:Org/Name", "git@gh-www:Org/Name.git",
    # 새는 꼴(false negative) — 사용자·토큰·포트·git 스킴·www 도 같은 GitHub 이름이다
    "https://someone" "@github.com/Org/Name.git", "https://ghp_SECRET123" "@github.com/Org/Name.git",  # 개인 리터럴 검사가 email 로 읽지 않게 나눈다
    # 비밀번호 꼴은 글을 나눠 적는다 — 커밋 훅의 비밀 가리기가 한 덩어리 `사용자:비번@` 을 가린다
    "https://user:" "SECRETpw" "@github.com/Org/Name", "ssh://git@github.com:22/Org/Name.git",
    "git://github.com/Org/Name", "git://github.com/Org/Name.git", "https://www.github.com/Org/Name.git",
    "git@www.github.com:Org/Name.git", "ssh://git@www.github.com/Org/Name.git", "ssh://github.com/Org/Name",
])
def test_github_forms_yield_owner_name(url):
    got = repos.origin_id(url, resolve=_resolver(GH_TABLE))
    assert got == "Org/Name"
    assert repos.is_github(got)
    assert repos.github_of(url, resolve=_resolver(GH_TABLE)) == "org/name"
    assert "SECRET" not in got and "@" not in got, "주소의 자격 증명이 정체성에 들어갔다"


@pytest.mark.parametrize("url, want", [
    # 점 없는 scp 호스트가 github.com 이 아니면 GitHub 가 아니다(false positive)
    ("git@nas:team/proj.git", "//nas/team/proj"), ("nas:team/proj.git", "//nas/team/proj"),
    ("git@gitea-lan:team/proj.git", "//gitea-lan/team/proj"),
    ("git@gitlab.example.com:o/n.git", "//gitlab.example.com/o/n"),
    ("https://token@example.com/o/n", "//example.com/o/n"),
    ("ssh://git@host:2222/o/n.git", "//host:2222/o/n"),
    ("/srv/me/remote/app.git", "/srv/me/remote/app"), ("file:///srv/me/remote/app.git", "/srv/me/remote/app"),
    ("//gitlab.example.com/o/n", "//gitlab.example.com/o/n"),
    ("https://notgithub.com/o/n.git", "//notgithub.com/o/n"),
])
def test_non_github_forms_stay_non_github(url, want):
    table = dict(GH_TABLE, **{"gitea-lan": "gitea.lan"})
    got = repos.origin_id(url, resolve=_resolver(table))
    assert got == want
    assert not repos.is_github(got)
    assert repos.github_of(url, resolve=_resolver(table)) == ""


def test_alias_host_names_the_resolved_host():
    """별칭이 다른 호스트로 풀리면 정체성의 호스트 칸은 별칭 글 그대로다 — `ssh -G` 결과는 판별에만 쓴다(같은 별칭은 늘 같은 글)."""
    assert repos.origin_id("git@gitea-lan:team/proj.git", resolve=_resolver({"gitea-lan": "gitea.lan"})) \
        == "//gitea-lan/team/proj"


def test_alias_unresolvable_keeps_old_github_reading():
    """`ssh` 가 없거나 실패해 별칭을 못 풀면(None) 옛 판처럼 GitHub 별칭으로 읽는다 — #1267 T4 가 그 꼴에 기댄다."""
    assert repos.origin_id("git@github-team-merge:Org/Name.git", resolve=lambda alias: None) == "Org/Name"
    assert repos.origin_id("git@nas:team/proj.git", resolve=lambda alias: None) == "team/proj"


def test_default_resolver_reads_ssh_G_hostname(monkeypatch):
    """기본 판별기는 `ssh -G <별칭>` 의 `hostname` 줄을 읽는다(소문자). 실패·없음은 None."""
    calls = []

    class _P:
        returncode = 0
        stdout = "user git\nhostname GitHub.com\nport 22\n"

    monkeypatch.setattr(repos.subprocess, "run", lambda argv, **kw: calls.append(argv) or _P())
    repos._ssh_hostname.cache_clear()
    assert repos._ssh_hostname("github-team-merge") == "github.com"
    assert calls == [["ssh", "-G", "github-team-merge"]]

    def boom(*_a, **_kw):
        raise FileNotFoundError("ssh")

    monkeypatch.setattr(repos.subprocess, "run", boom)
    repos._ssh_hostname.cache_clear()
    assert repos._ssh_hostname("nas") is None

    class _Bad:
        returncode = 255
        stdout = ""

    monkeypatch.setattr(repos.subprocess, "run", lambda argv, **kw: _Bad())
    repos._ssh_hostname.cache_clear()
    assert repos._ssh_hostname("nas") is None
    repos._ssh_hostname.cache_clear()


def test_alias_dash_option_is_not_passed_to_ssh(monkeypatch):
    """별칭은 `[A-Za-z0-9_-]` 라 `-` 로 시작할 수 있다 — `ssh -G -oProxyCommand…` 같은 옵션 오인을 막아 띄우지 않는다."""
    monkeypatch.setattr(repos.subprocess, "run", lambda *a, **kw: pytest.fail("옵션 꼴 별칭으로 ssh 를 띄웠다"))
    repos._ssh_hostname.cache_clear()
    assert repos._ssh_hostname("-oProxyCommand") is None
    repos._ssh_hostname.cache_clear()


# ------------------------------------------------------------------ 범위(이슈 #20179 판 3)

def test_no_issue_scope_never_meets_a_repo_key():
    """이슈 없는 줄의 범위 키 `-` 는 저장소 키 규칙에 안 맞아 등록 키·「저장소 없음」·「안 정함」과 안 겹친다."""
    assert repos.NO_ISSUE == "-" and repos.NO_ISSUE_NAME == "이슈 없음"
    assert not repos.KEY_RE.match(repos.NO_ISSUE)
    assert len({repos.NO_ISSUE, repos.NO_REPO, ""}) == 3


def test_scope_is_the_one_judgment_or_no_issue(conn, monkeypatch):
    """범위는 `repo_key_for` 하나로 판정한다 — 이슈가 없으면 `-`. 여러 이슈는 겹침을 빼고 이슈마다 한 번 묻는다."""
    pid = tracker.project_create(conn, "proj", "프로젝트")
    repos.add(conn, "r1", github="o/r1", base="main")
    repos.set_default(conn, "proj", "r1")
    tagged, by_project, none, plain = (tracker.create(conn, t, size="S", tags=tags) for t, tags in (
        ("꼬리표", "repo:ghost"), ("프로젝트", ""), ("저장소 없음", "repo:none"), ("아무것도", "")))
    conn.execute("INSERT INTO issue_project(issue_id, project_id) VALUES(?,?)", (by_project, pid))
    conn.commit()
    assert repos.scope_of(conn, None) == repos.NO_ISSUE
    want = {tagged: "ghost", by_project: "r1", none: repos.NO_REPO, plain: ""}
    for iid, key in want.items():
        assert repos.scope_of(conn, iid) == key == repos.repo_key_for(conn, iid)
    asked, real = [], repos.repo_key_for
    monkeypatch.setattr(repos, "repo_key_for", lambda c, issue_id=None: asked.append(issue_id) or real(c, issue_id))
    assert repos.scopes_of(conn, [plain, tagged, plain, by_project, none, tagged]) == want
    assert sorted(asked) == sorted(want) and repos.scopes_of(conn, []) == {}


def test_scope_ids_is_scope_of_in_bulk(conn, monkeypatch):
    """목록 보기가 보는 저장소로 거르는 재료(이슈 #20179 판 4 작업 4) — `scope_ids(conn, 키)` 는 이슈(`issue_task`)마다 `scope_of` 를
    부른 것과 같은 집합을 질의 몇 번으로 낸다. 갈래 다섯 — 꼬리표(빈 값은 건너뛴다)·프로젝트 기본(연결 차례 첫째)·화면 보내기로 온
    관제소 요청·저장소 없음·안 정함. 「전체」(None)는 거르지 않는다(None)."""
    monkeypatch.setattr(config, "SELF_REPO", ("wdself", ""))
    for key, name in (("p1", "하나"), ("p2", "둘"), (tracker.SCREEN_SEND_PROJECT, "관제소")):
        tracker.project_create(conn, key, name)
    repos.add(conn, "r1", github="o/r1", base="main")
    repos.add(conn, "r2", github="o/r2", base="main")
    repos.set_default(conn, "p1", "r1")
    repos.set_default(conn, "p2", "r2")
    pid = {r["key"]: r["id"] for r in conn.execute("SELECT id, key FROM project")}
    made = {}
    for name, tags in (("꼬리표", "repo:r2"), ("빈 꼬리표 뒤", "repo:,repo:r1"), ("둘째 연결", ""), ("첫째 연결", ""),
                       ("꼬리표가 이긴다", "repo:ghost"), ("보내기", ""), ("없음", "repo:none"), ("아무것도", "")):
        made[name] = tracker.create(conn, name, size="S", tags=tags)
    link = [("둘째 연결", "p2"), ("둘째 연결", "p1"), ("첫째 연결", "p1"), ("꼬리표가 이긴다", "p1"),
            ("보내기", tracker.SCREEN_SEND_PROJECT)]
    for name, key in link:
        conn.execute("INSERT INTO issue_project(issue_id, project_id) VALUES(?,?)", (made[name], pid[key]))
    conn.execute("UPDATE issue SET src_kind=?, src_detail=? WHERE id=?", (*tracker.SCREEN_SEND_SRC, made["보내기"]))
    conn.commit()
    ids = [r[0] for r in conn.execute("SELECT id FROM issue_task")]
    one = repos.scopes_of(conn, ids)
    assert {one[made[n]] for n in made} == {"r1", "r2", "ghost", "wdself", repos.NO_REPO, ""}
    for key in ("r1", "r2", "ghost", "wdself", repos.NO_REPO, "", "모름"):
        assert repos.scope_ids(conn, key) == {i for i, k in one.items() if k == key}, key
    assert repos.scope_ids(conn, None) is None
    monkeypatch.setattr(config, "SELF_REPO", ("", ""))                # 관제소가 든 저장소를 모르면 보내기도 「안 정함」
    assert made["보내기"] in repos.scope_ids(conn, "") and repos.scope_of(conn, made["보내기"]) == ""


# ------------------------------------------------------------------ 이슈 없는 줄의 범위는 작업 폴더가 정한다(이슈 #20179 판 4, 판단 55·57)

def test_dir_scope_follows_the_working_folder(conn, tmp_path, monkeypatch):
    """폴더 넷 — 등록 저장소 하위, 중립 작업 폴더, 등록 밖, 빈 글. 빈 글만 `-`(이슈 없음)이고 나머지는 저장소 키나 `none`."""
    neutral = tmp_path / "no-repo"
    monkeypatch.setattr(config, "NEUTRAL_DIR", str(neutral))
    for key in ("aa", "bb"):
        repos.add(conn, key, github=f"o/{key}", base="main")
        repos.bind(conn, key, "local", str(tmp_path / key))
    assert repos.dir_scope(conn, str(tmp_path / "aa" / "deep" / "er")) == "aa"
    assert repos.dir_scope(conn, str(tmp_path / "bb")) == "bb"
    assert repos.dir_scope(conn, str(neutral)) == repos.NO_REPO
    assert repos.dir_scope(conn, str(neutral / "work")) == repos.NO_REPO
    assert repos.dir_scope(conn, str(tmp_path / "elsewhere")) == repos.NO_REPO
    assert repos.dir_scope(conn, str(tmp_path / "aa-fork")) == repos.NO_REPO      # 이름만 겹친 폴더는 남이다
    assert repos.dir_scope(conn, "") == repos.dir_scope(conn, None) == repos.NO_ISSUE


def test_dir_scope_takes_the_longest_registered_path_and_neutral_wins(conn, tmp_path, monkeypatch):
    """겹친 등록 경로는 가장 긴 것이 이기고, 중립 작업 폴더가 등록 경로 안에 있어도 중립이 먼저다. 경로가 빈 등록은 건너뛴다."""
    monkeypatch.setattr(config, "NEUTRAL_DIR", str(tmp_path / "outer" / "neutral"))
    for key, path in (("outer", tmp_path / "outer"), ("inner", tmp_path / "outer" / "inner"), ("blank", "")):
        repos.add(conn, key, github=f"o/{key}", base="main")
        repos.bind(conn, key, "local", str(path))
    assert repos.dir_scope(conn, str(tmp_path / "outer" / "inner" / "x")) == "inner"
    assert repos.dir_scope(conn, str(tmp_path / "outer" / "other")) == "outer"
    assert repos.dir_scope(conn, str(tmp_path / "outer" / "neutral" / "x")) == repos.NO_REPO


def test_dir_scope_and_repo_at_share_the_path_match(tmp_path):
    """폴더 → 저장소 견주기는 한 함수다(`repos.longest_match`) — 가장 긴 일치, 심링크는 푼다, 이름만 겹치면 남."""
    (tmp_path / "ln").symlink_to(tmp_path / "bb")
    entries = [("a", str(tmp_path / "aa")), ("in", str(tmp_path / "aa" / "in")), ("ln", str(tmp_path / "ln")), ("none", "")]
    assert repos.longest_match(str(tmp_path / "aa" / "in" / "z"), entries) == "in"
    assert repos.longest_match(str(tmp_path / "bb" / "z"), entries) == "ln"
    assert repos.longest_match(str(tmp_path / "aa-x"), entries) is None
    assert repos.longest_match("", entries) is None
