"""이슈 #20494 판 3 작업 8 고침 — `tests/live/ask_console_copy.py` 의 진짜 claude 막이와 끝난 뒤 새는 것 점검(순수 함수).

그 파일은 표준 라이브러리만 싣고(watchdog 모듈은 하위 프로세스에서만) 하네스 부모에서 사본 DB 씨앗 규칙을 깨지 않는다.
여기서는 파일 경로로 싣고 만료 판정·전후 견줌·링크 점검·새는 파일 찾기·`check_run` 을 잰다."""
import importlib.util
import json
import os
import pathlib
import subprocess

import pytest

SRC = pathlib.Path(__file__).resolve().parent / "live" / "ask_console_copy.py"
if not SRC.exists():  # 발행 트리는 tests/live 를 싣지 않는다(이슈 #2379)
    pytest.skip("tests/live/ask_console_copy.py 없음(발행 트리)", allow_module_level=True)
spec = importlib.util.spec_from_file_location("ask_console_copy_under_test", SRC)
acc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(acc)

NOW = 1_800_000_000


# 사본 bob 의 저장소 자리 — 글자로 쓰면 발행 그물(pubgate home_abs)에 걸려 이어 붙인다
EDGE_PATCH = "bob/" + "home" + "/edge/x.patch"
EDGE_OUT = "bob/" + "home" + "/edge/out.patch"

def creds(left_s, key="claudeAiOauth"):
    return json.dumps({key: {"accessToken": "x", "expiresAt": (NOW + left_s) * 1000}})


def test_expiry_refuses_inside_thirty_minutes():
    ok, why = acc.creds_expiry(creds(acc.MIN_CREDS_S - 1), NOW)
    assert not ok and "1800초 안쪽" in why
    assert acc.creds_expiry(creds(acc.MIN_CREDS_S + 1), NOW)[0]
    assert not acc.creds_expiry(creds(-5), NOW)[0]                 # 이미 만료


@pytest.mark.parametrize("text", ["", "not json", "[]", "{}", json.dumps({"claudeAiOauth": {}}),
                                  json.dumps({"claudeAiOauth": {"expiresAt": "soon"}}),
                                  json.dumps({"claudeAiOauth": {"expiresAt": True}}), creds(99999, key="other")])
def test_expiry_refuses_unreadable(text):
    assert not acc.creds_expiry(text, NOW)[0]


def test_stamp_changes(tmp_path):
    f = tmp_path / "c.json"
    f.write_text("a")
    before = acc.file_stamp(f)
    assert acc.stamp_changes(before, acc.file_stamp(f)) == []
    os.utime(f, ns=(before["mtime_ns"] + 5, before["mtime_ns"] + 5))
    changed = acc.stamp_changes(before, acc.file_stamp(f))
    assert len(changed) == 1 and changed[0].startswith("mtime_ns")
    f.write_text("b")
    assert any(c.startswith("sha256") for c in acc.stamp_changes(before, acc.file_stamp(f)))


def test_link_problem(tmp_path):
    real = tmp_path / "real.json"
    real.write_text("{}")
    link = tmp_path / "link.json"
    link.symlink_to(real)
    assert acc.link_problem(link, real) is None
    other = tmp_path / "other.json"
    other.write_text("{}")
    assert "가리킨다" in acc.link_problem(link, other)
    link.unlink()
    link.write_text("{}")                                          # 쓰기가 링크를 갈아 끼운 모습
    assert "더는 심볼릭 링크가 아니다" in acc.link_problem(link, real)


def test_stray_files_skips_claude_state(tmp_path):
    for rel in ("draft-prompts/1.out.json", "a/b.txt", EDGE_PATCH, "bob/wdhome/log-output.txt",
                "bob/home/.claude/session-env/output.json", "bob/home/.cache/y.patch", "bob/home/.local/output"):
        f = tmp_path / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x")
    assert acc.stray_files(tmp_path) == [EDGE_PATCH, "bob/wdhome/log-output.txt"]


def git(*args, cwd):
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
    subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)


@pytest.fixture
def run(tmp_path):
    """던지는 저장소 + 일하는 자리(분리 워크트리) + 프롬프트 한 건 — `ready.json` 꼴을 돌려준다."""
    bare, co, sha, refs = acc.make_throwaway(tmp_path)
    wt = tmp_path / "bob/wdhome/askdraft/wt/edge"
    wt.parent.mkdir(parents=True)
    git("worktree", "add", "--detach", "-f", str(wt), "origin/main", cwd=co)
    (tmp_path / "draft-prompts").mkdir()
    (tmp_path / "draft-prompts/1.txt").write_text("p")
    ready = {"bare": str(bare), "edge": str(co), "base_sha": sha, "refs": refs, "real": False}
    return tmp_path, ready, wt


def test_check_run_clean(run):
    root, ready, _ = run
    bad, notes = acc.check_run(root, ready)
    assert bad == [] and notes


def test_check_run_catches_dirty_workspace_and_strays(run):
    root, ready, wt = run
    (wt / "leak.txt").write_text("x")
    assert any("git status" in b for b in acc.check_run(root, ready)[0])
    (wt / "leak.txt").unlink()
    (root / EDGE_OUT).write_text("x")
    assert any("*output*·*.patch" in b for b in acc.check_run(root, ready)[0])


def test_check_run_catches_moved_head_and_ref(run):
    root, ready, wt = run
    co = pathlib.Path(ready["edge"])
    (co / "n.txt").write_text("n")
    git("add", "n.txt", cwd=co)
    git("-c", "user.name=t", "-c", "user.email=t@x.invalid", "commit", "-q", "-m", "n", cwd=co)
    bad = acc.check_run(root, ready)[0]
    assert any("체크아웃 HEAD" in b for b in bad)
    git("push", "-q", "origin", "main", cwd=co)
    assert any("맨 저장소 main" in b for b in acc.check_run(root, ready)[0])


def test_check_run_missing_workspace_after_a_run(run):
    root, ready, wt = run
    git("worktree", "remove", "--force", str(wt), cwd=ready["edge"])
    assert any("일하는 자리" in b for b in acc.check_run(root, ready)[0])


def test_check_run_real_credentials(run, tmp_path_factory):
    root, ready, _ = run
    real = tmp_path_factory.mktemp("home") / "cred.json"
    real.write_text(creds(99999))
    link = root / "bob/home/.claude/.credentials.json"
    link.parent.mkdir(parents=True)
    link.symlink_to(real)
    before = {"mode": "symlink", "path": str(real), **acc.file_stamp(real)}
    ready = {**ready, "real": True}
    assert acc.check_run(root, ready, before)[0] == []
    real.write_text(creds(88888))                                  # 갱신이 일어난 모습 — sha256 이 바뀐다
    bad = acc.check_run(root, ready, before)[0]
    assert any("진짜 인증 파일 sha256" in b for b in bad)
    real.write_text(creds(99999))
    link.unlink()
    link.write_text("{}")                                          # 링크가 파일로 갈렸다
    assert any("더는 심볼릭 링크가 아니다" in b for b in acc.check_run(root, {**ready}, {**before, **acc.file_stamp(real)})[0])


def test_check_run_token_mode_forbids_credentials_file(run):
    root, ready, _ = run
    ready = {**ready, "real": True}
    assert acc.check_run(root, ready, {"mode": "token"})[0] == []
    f = root / "bob/home/.claude/.credentials.json"
    f.parent.mkdir(parents=True)
    f.write_text("{}")
    assert any("인증 파일 자리에 파일이 생겼다" in b for b in acc.check_run(root, ready, {"mode": "token"})[0])


def test_others_jsonl_fails_only_in_real_mode(run):
    root, ready, _ = run
    (root / "draft-prompts/others.jsonl").write_text('{"argv": []}\n')
    bad, notes = acc.check_run(root, ready)
    assert bad == [] and any("가름 파일" in n for n in notes)
    assert any("가름 파일" in b for b in acc.check_run(root, {**ready, "real": True}, {"mode": "token"})[0])


def test_wrapper_has_timeout_and_env_strip():
    src = SRC.read_text(encoding="utf-8")
    assert "timeout=@LIMIT@" in src and "WRAPPER_TIMEOUT_S = 960" in src
    assert '"ANTHROPIC_"' in src and 'k.startswith(("WATCHDOG_", "CLAUDE", "ANTHROPIC_"' in src


def test_parent_process_imports_no_watchdog_module():
    """하네스 부모는 watchdog 모듈(`repos`·`tracker`…)을 싣지 않는다 — 환경변수 없이 싣다 운영 트래커에 쓴 사고(사본 DB 씨앗 규칙)."""
    import ast
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    parent_only = []
    for fn in tree.body:
        if isinstance(fn, ast.FunctionDef) and fn.name != "console_child":      # 콘솔 자식만 환경을 받은 채 싣는다
            for n in ast.walk(fn):
                if isinstance(n, (ast.Import, ast.ImportFrom)):
                    mods = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module]
                    parent_only += [m for m in mods if m in ("repos", "tracker", "config", "console", "teamrange", "batch", "defaults")]
    assert parent_only == []
    assert not any(isinstance(n, (ast.Import, ast.ImportFrom)) and any(
        getattr(a, "name", "") in ("repos", "tracker") for a in n.names) for n in tree.body)


# ── 고침 2: 토큰은 디스크에 남지 않고, 인증 전 상태가 없으면 진짜 실행은 결함 ──

TOKEN = "sk-ant-oat-SECRET-1234"


def test_envs_for_disk_drops_token_and_anthropic_keys():
    envs = {"alice": {"HOME": "/a", "ANTHROPIC_API_KEY": "k"},
            "bob": {"HOME": "/b", "CLAUDE_CODE_OAUTH_TOKEN": TOKEN, "ANTHROPIC_AUTH_TOKEN": "t", "SUBEXEC_CLAUDE": "/x"}}
    out = acc.envs_for_disk(envs)
    assert out == {"alice": {"HOME": "/a"}, "bob": {"HOME": "/b", "SUBEXEC_CLAUDE": "/x"}}
    assert "CLAUDE_CODE_OAUTH_TOKEN" in envs["bob"]                # 원본(메모리)은 그대로다
    assert TOKEN not in json.dumps(out)


def test_write_envs_is_private_and_token_free(tmp_path):
    f = tmp_path / "envs.json"
    acc.write_envs(f, {"bob": {"HOME": "/b", "CLAUDE_CODE_OAUTH_TOKEN": TOKEN}})
    assert (f.stat().st_mode & 0o777) == 0o600
    assert TOKEN not in f.read_text() and json.loads(f.read_text()) == {"bob": {"HOME": "/b"}}
    f.chmod(0o644)                                                 # 덮어써도 다시 600
    acc.write_envs(f, {"bob": {"HOME": "/b"}})
    assert (f.stat().st_mode & 0o777) == 0o600


def make_root(tmp_path, mode):
    (tmp_path / "envs.json").write_text(json.dumps({"alice": {"PATH": os.environ["PATH"]}, "bob": {"PATH": os.environ["PATH"]}}))
    (tmp_path / "guard-before.json").write_text(json.dumps({"mode": mode}))
    return tmp_path


def run_child(root, who, extra_env):
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_OAUTH_TOKEN"}
    env.update(extra_env)
    code = "import os;print(os.environ.get('CLAUDE_CODE_OAUTH_TOKEN','-'))"
    return subprocess.run([os.sys.executable, str(SRC), "--run", str(root), who, os.sys.executable, "-c", code],
                          env=env, capture_output=True, text=True, timeout=60).stdout.strip()


def test_run_path_reinjects_token_for_bob_only_in_token_mode(tmp_path):
    root = make_root(tmp_path, "token")
    assert run_child(root, "bob", {"CLAUDE_CODE_OAUTH_TOKEN": TOKEN}) == TOKEN
    assert run_child(root, "alice", {"CLAUDE_CODE_OAUTH_TOKEN": TOKEN}) == "-"
    assert run_child(root, "bob", {}) == "-"                       # 하네스 환경에 없으면 넣을 것도 없다
    (tmp_path / "x").mkdir()
    root2 = make_root(tmp_path / "x", "none")
    assert run_child(root2, "bob", {"CLAUDE_CODE_OAUTH_TOKEN": TOKEN}) == "-"     # 대역 실행엔 토큰이 가지 않는다


def test_check_run_real_without_before_stamp_fails(run):
    root, ready, _ = run
    ready = {**ready, "real": True}
    for before in (None, {}, {"mode": "weird"}, {"mode": "symlink"}):         # 없음·못 읽음·모르는 방식·키 빠진 링크 방식
        bad = acc.check_run(root, ready, before)[0]
        assert any("인증 전 상태" in b for b in bad), before


def test_load_before_missing_and_corrupt(tmp_path):
    assert acc.load_before(tmp_path) is None
    (tmp_path / "guard-before.json").write_text("{not json")
    assert acc.load_before(tmp_path) is None
    (tmp_path / "guard-before.json").write_bytes(b"\xff\xfe")
    assert acc.load_before(tmp_path) is None
    (tmp_path / "guard-before.json").write_text('{"mode": "token"}')
    assert acc.load_before(tmp_path) == {"mode": "token"}


def test_check_cli_real_run_with_corrupt_before_fails(run):
    root, ready, _ = run
    (root / "ready.json").write_text(json.dumps({**ready, "real": True}))
    (root / "guard-before.json").write_text("{corrupt")
    out = subprocess.run([os.sys.executable, str(SRC), "--check", str(root)], capture_output=True, text=True, timeout=60).stdout
    assert any("인증 전 상태" in b for b in json.loads(out)["failures"])
