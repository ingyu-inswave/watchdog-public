"""`bin/merge-request` — 저장소 자동 판별과 `--repo` 덮어쓰기(이슈 #170).

claude-home 세션이 `i167-console-rail` 을 등록했을 때(2026-08-25) 큐는 그
브랜치를 EdgeSquare 에서 찾다 못 찾고 terminal 실패로 내렸다. 세션이 저장소를
말할 방법도, 말해야 한다는 사실을 알 방법도 없었다 — 그래서 판별을 CLI 가 한다.
그물은 cwd 판별이 진짜 `git rev-parse` 를 지나 워크트리에서도 메인 체크아웃으로
떨어지는지, `--repo` 가 판별을 이기는지를 잰다.

이슈 #1709 부터 판별의 근거는 cwd 가 아니라 **브랜치가 사는 등록 저장소**다 — cwd 판별은 등록 안 된 저장소의
거절과, 어디서도 잴 수 없을 때의 대체 자리로만 남는다(큐 1426: cwd 는 EdgeSquare, 브랜치는 claude-home).
"""
import importlib.machinery
import importlib.util
import os
import subprocess
import urllib.parse
import urllib.request

import pytest

import config

CLI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "bin", "merge-request")


def _cli_module():
    spec = importlib.util.spec_from_loader(
        "merge_request_cli",
        importlib.machinery.SourceFileLoader("merge_request_cli", CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def _mod_once():
    return _cli_module()


@pytest.fixture
def mod(_mod_once):
    """모듈 하나를 돌려 쓴다. CLI 는 사이트 기본 저장소를 읽지 않는다(이슈 #20179 — git 밖이면 거절이지 기본값이 아니다)."""
    return _mod_once


def _git(cwd, *args):
    subprocess.run(("git",) + args, cwd=str(cwd), check=True,
                   capture_output=True, text=True)


def _repo(path):
    """커밋 1개짜리 저장소 — 워크트리를 달려면 HEAD 가 있어야 한다."""
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q", "-b", "main")
    _git(path, "config", "user.email", "t@t")
    _git(path, "config", "user.name", "t")
    (path / "f").write_text("x", encoding="utf-8")
    _git(path, "add", "f")
    _git(path, "commit", "-qm", "c")
    return path


# ── 인자 파싱 ───────────────────────────────────────────────────────────

def test_parse_args_without_repo_leaves_it_blank(mod):
    assert mod.parse_args(["7", "b", "--green", "초록"]) == (7, "b", "초록", "", "", "")


def test_parse_args_reads_trailing_repo(mod):
    assert mod.parse_args(["7", "b", "--green", "초록", "--repo", "claude"]) \
        == (7, "b", "초록", "claude", "", "")


def test_parse_args_keeps_rejecting_malformed(mod):
    """옛 엄격 검사가 `--repo` 를 얹어도 그대로 산다 — 자리·개수·플래그 이름."""
    for args in ([],
                 ["7", "b", "--green"],                    # 개수 부족
                 ["abc", "b", "--green", "초록"],           # 이슈번호 아님
                 ["7", "b", "--gren", "초록"],              # 플래그 오타
                 ["7", " ", "--green", "초록"],             # 빈 브랜치
                 ["7", "b", "--green", "  "],              # 빈 근거
                 ["7", "b", "--green", "초록", "--repo"],    # 값 없는 --repo
                 ["7", "b", "--green", "초록", "--repo", " "],
                 ["7", "b", "--green", "초록", "--rep", "claude"],
                 ["7", "b", "--repo", "claude", "--green", "초록"],
                 # 예측 플래그(이슈 #1539) — 둘 이상·되풀이·오타·앞자리는 거절한다
                 ["7", "b", "--green", "초록", "--check", "--wait"],
                 ["7", "b", "--green", "초록", "--wait", "--wait"],
                 ["7", "b", "--green", "초록", "--repo", "claude", "--repo", "edge"],
                 ["7", "b", "--green", "초록", "--anyways"],
                 ["7", "b", "--check", "--green", "초록"],
                 ["7", "b", "--green", "--wait"]):
        assert mod.parse_args(args) is None, args


def test_parse_args_reads_one_prediction_flag_in_either_order(mod):
    """`--check`·`--wait`·`--anyway` 는 서버 mode 로 바뀌고, `--repo` 와 앞뒤가 바뀌어도 같다(이슈 #1539)."""
    for flag, mode in (("--check", "check"), ("--wait", "wait"), ("--anyway", "anyway")):
        assert mod.parse_args(["7", "b", "--green", "초록", flag]) == (7, "b", "초록", "", mode, "")
        assert mod.parse_args(["7", "b", "--green", "초록", flag, "--repo", "claude"]) \
            == (7, "b", "초록", "claude", mode, "")
        assert mod.parse_args(["7", "b", "--green", "초록", "--repo", "claude", flag]) \
            == (7, "b", "초록", "claude", mode, "")


def test_parses_pan_flag(mod, monkeypatch):
    """`--pan <판>` 은 판 번호다(이슈 #1779) — 다른 선택 인자와 순서가 자유롭고, 쿼리 `pan` 으로 실린다."""
    assert mod.parse_args(["7", "b", "--green", "초록", "--pan", "2"]) == (7, "b", "초록", "", "", "2")
    assert mod.parse_args(["7", "b", "--green", "초록", "--repo", "claude", "--pan", "3", "--anyway"]) \
        == (7, "b", "초록", "claude", "anyway", "3")
    monkeypatch.setattr(mod, "detect_repo", lambda: ("claude", "/x"))
    assert "pan" not in _capture(mod, monkeypatch, ["x", "7", "b", "--green", "초록"])
    q = _capture(mod, monkeypatch, ["x", "7", "b", "--green", "초록", "--pan", "2"])
    assert q["pan"] == ["2"] and q["repo"] == ["claude"]


def test_rejects_non_integer_pan(mod):
    for args in (["7", "b", "--green", "초록", "--pan"],
                 ["7", "b", "--green", "초록", "--pan", "x"],
                 ["7", "b", "--green", "초록", "--pan", "0"],
                 ["7", "b", "--green", "초록", "--pan", "-1"],
                 ["7", "b", "--green", "초록", "--pan", "2.0"],
                 ["7", "b", "--green", "초록", "--pan", "٢"],
                 ["7", "b", "--green", "초록", "--pan", "1234567"],
                 ["7", "b", "--green", "초록", "--pan", "9" * 5000],
                 ["7", "b", "--green", "초록", "--pan", "1", "--pan", "2"],
                 ["7", "b", "--green", "--pan", "2"]):
        assert mod.parse_args(args) is None, args


# ── cwd 자동 판별 ───────────────────────────────────────────────────────

def test_detect_repo_from_main_checkout(mod, tmp_path):
    a, b = _repo(tmp_path / "a"), _repo(tmp_path / "b")
    repos = {"edge": {"path": str(a)}, "claude": {"path": str(b)}}
    assert mod.detect_repo(str(a), repos) == ("edge", str(a))
    assert mod.detect_repo(str(b), repos) == ("claude", str(b))


def test_detect_repo_from_worktree_lands_on_main_checkout(mod, tmp_path):
    """**이 판의 핵심.** 워크트리의 `.git` 은 파일이라 `--git-dir` 은
    `<메인>/.git/worktrees/<이름>` 을 낸다 — `--git-common-dir` 이라야 저장소로
    떨어진다. 등록하는 세션은 늘 워크트리 안에 있다."""
    b = _repo(tmp_path / "b")
    wt = tmp_path / "wt" / "i167"
    _git(b, "worktree", "add", "-q", "-b", "i167", str(wt))
    repos = {"edge": {"path": str(_repo(tmp_path / "a"))},
             "claude": {"path": str(b)}}
    assert mod.detect_repo(str(wt), repos) == ("claude", str(b))


def test_detect_repo_normalizes_symlinked_registry_path(mod, tmp_path):
    """`~/.claude` 는 심링크를 타고 오는 경로가 흔하다 — 문자열 비교면 못 맞춘다."""
    b = _repo(tmp_path / "b")
    link = tmp_path / "link-to-b"
    os.symlink(str(b), str(link))
    assert mod.detect_repo(str(b), {"claude": {"path": str(link)}}) \
        == ("claude", str(b))


def test_detect_repo_outside_any_git_repo_is_blank_not_the_default(mod, tmp_path):
    """git 저장소가 아니면 키도 루트도 비운다 — 사이트 기본 저장소로 눕히지 않는다(이슈 #20179). 「저장소 없음」 세션의
    중립 작업 폴더에서 부르면 기본 줄(EdgeSquare)로 가던 길이다. 브랜치 소재로 고르거나 거절하는 것은 호출부다."""
    plain = tmp_path / "plain"
    plain.mkdir()
    repos = {"edge": {"path": str(_repo(tmp_path / "a"))}}
    assert mod.detect_repo(str(plain), repos) == ("", "")


def test_detect_repo_refuses_to_guess_inside_an_unregistered_repo(mod,
                                                                 tmp_path):
    """**등록 안 된 git 저장소를 기본값으로 눕히지 않는다**(독립 리뷰 I3).

    이 판이 중복 검사를 (repo, branch) 로 바꿔 동명 브랜치가 저장소마다 따로
    사는 것을 합법으로 만들었다 — 그래서 `~/git/남의프로젝트` 를 `edge` 로
    눕히면 워커가 EdgeSquare 의 **동명** 브랜치를 머지하고 그 워크트리를
    지운다. 키는 비우고 루트를 돌려 호출부가 그 경로를 이름 대며 거절한다."""
    other = _repo(tmp_path / "other")
    repos = {"edge": {"path": str(_repo(tmp_path / "a"))}}
    assert mod.detect_repo(str(other), repos) == ("", str(other))


def test_git_common_dir_blank_outside_repo(mod, tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    assert mod.git_common_dir(str(plain)) == ""
    assert mod.git_common_dir(str(_repo(tmp_path / "a"))).endswith("/.git")


def test_detect_repo_matches_live_registry(mod, monkeypatch):
    """레지스트리 실물로 1회 — claude-home 워크트리에서 `claude` 가 나온다.

    임시 저장소만 재면 등록 경로가 실제로 어디를 가리키는지는 아무도 안 본다.
    저장소 밖(다른 체크아웃으로 옮겨 돌리는 경우)에서는 잴 게 없으니 건너뛴다."""
    here = os.path.dirname(os.path.abspath(__file__))
    # 경로는 **레지스트리 상수**에서 읽는다 — `spec["path"]` 는 루트 conftest
    # 의 fail-closed 픽스처가 없는 tmp 경로로 돌려 놓은 값이라, 그걸로 재면
    # 이 단언은 *어디서 돌려도* 건너뛴다. 게다가 건너뛴 사유("등록된
    # claude-home 아래가 아니다")가 사실의 정반대라 아무도 안 본다.
    home = os.path.realpath(os.path.expanduser(config.CLAUDE_HOME_PATH))
    if not os.path.realpath(here).startswith(home + os.sep):
        pytest.skip("이 체크아웃은 등록된 claude-home 아래가 아니다")
    # 그 픽스처가 비운 자리를 이 테스트 동안만 실물로 되돌린다 — 재려는 게
    # 정확히 "등록 경로가 이 체크아웃을 가리키는가" 라서 tmp 경로로는 아무것도
    # 검증되지 않는다. 여기서 워커는 안 돈다(판별 함수 하나만 부른다).
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path",
                        config.CLAUDE_HOME_PATH)
    assert mod.detect_repo(here) == ("claude", home)


# ── 전송 ────────────────────────────────────────────────────────────────

def _capture(mod, monkeypatch, argv):
    """urlopen 을 가로채 요청 URL 만 본다 — 관제소는 안 탄다."""
    seen = {}

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b"ok"

    def _fake(req, timeout=0):
        seen["url"] = req.full_url
        return _Resp()

    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setattr(urllib.request, "urlopen", _fake)
    mod.main(argv)
    return urllib.parse.parse_qs(urllib.parse.urlparse(seen["url"]).query)


def test_main_sends_detected_repo(mod, monkeypatch):
    monkeypatch.setattr(mod, "detect_repo", lambda: ("claude", "/x"))
    q = _capture(mod, monkeypatch, ["x", "7", "b", "--green", "초록"])
    assert q["repo"] == ["claude"] and q["branch"] == ["b"]


def test_main_repo_flag_overrides_detection(mod, monkeypatch):
    """사람이 말하면 판별은 안 돈다 — 덮어쓰기지 힌트가 아니다."""
    def _boom():
        raise AssertionError("--repo 가 있으면 자동 판별을 부르지 않는다")
    monkeypatch.setattr(mod, "detect_repo", _boom)
    q = _capture(mod, monkeypatch, ["x", "7", "b", "--green", "초록",
                                    "--repo", "claude"])
    assert q["repo"] == ["claude"]


def test_main_sends_mode_only_when_a_flag_is_given(mod, monkeypatch):
    """예측 플래그는 `mode` 로 실린다 — 플래그가 없으면 칸을 아예 안 보낸다(옛 서버도 같은 요청을 받는다, 이슈 #1539)."""
    monkeypatch.setattr(mod, "detect_repo", lambda: ("claude", "/x"))
    assert "mode" not in _capture(mod, monkeypatch, ["x", "7", "b", "--green", "초록"])
    for flag, mode in (("--check", "check"), ("--wait", "wait"), ("--anyway", "anyway")):
        q = _capture(mod, monkeypatch, ["x", "7", "b", "--green", "초록", flag])
        assert q["mode"] == [mode] and q["repo"] == ["claude"]


def test_main_prints_the_whole_conflict_refusal(mod, monkeypatch):
    """409(충돌 예측)는 상대·파일 목록과 고를 명령까지 싣는다 — 400자에서 자르면 `--wait` 명령이 잘려 나간다."""
    import io
    import urllib.error
    monkeypatch.setattr(mod, "detect_repo", lambda: ("claude", "/x"))
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    body = ("등록하지 않았다 — 충돌이 예측된다\n" + "파일 " * 300 + "\n권장: merge-request 7 b --wait").encode()

    def _refuse(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 409, "Conflict", {}, io.BytesIO(body))
    monkeypatch.setattr(urllib.request, "urlopen", _refuse)
    with pytest.raises(SystemExit) as e:
        mod.main(["x", "7", "b", "--green", "초록"])
    msg = str(e.value)
    assert msg.startswith("등록하지 못했다 409: 등록하지 않았다") and msg.endswith("--wait")


def test_main_rejects_unknown_repo_before_sending(mod, monkeypatch):
    """fail-closed — 모르는 키를 서버까지 들고 가지 않는다."""
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")

    def _no(req, timeout=0):
        raise AssertionError("전송하면 안 된다")
    monkeypatch.setattr(urllib.request, "urlopen", _no)
    with pytest.raises(SystemExit) as e:
        mod.main(["x", "7", "b", "--green", "초록", "--repo", "nope"])
    assert "nope" in str(e.value) and config.MERGE_REPO_DEFAULT in str(e.value)


def test_main_rejects_an_unregistered_git_repo(mod, monkeypatch, tmp_path):
    """등록 안 된 git 저장소에서 부르면 **거절**한다(독립 리뷰 I3).

    기본값으로 눕히면 `~/git/남의프로젝트` 에서 등록한 `feature/x` 가
    `repo=edge` 로 앉고, 워커는 EdgeSquare 의 **동명** `feature/x` 를 develop
    에 머지하고 게이트를 돌리고 그 워크트리를 백업·제거한다. 동명 브랜치가
    저장소마다 따로 사는 걸 이 판이 합법으로 만들었으니(중복 검사가
    (repo, branch)) 그 오배송은 가정이 아니라 이 판이 연 문이다.

    거절 문구는 **해석된 루트**와 **유효한 키**와 **`--repo`** 셋을 다 말해야
    한다 — 셋 중 하나라도 빠지면 세션이 다음에 무엇을 칠지 모른다."""
    other = _repo(tmp_path / "other")
    monkeypatch.chdir(other)
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")

    def _no(req, timeout=0):
        raise AssertionError("전송하면 안 된다")
    monkeypatch.setattr(urllib.request, "urlopen", _no)
    with pytest.raises(SystemExit) as e:
        mod.main(["x", "7", "b", "--green", "초록"])
    msg = str(e.value)
    assert os.path.realpath(str(other)) in msg, "어디를 못 알아봤는지 말해야 한다"
    for key in config.MERGE_REPOS:
        assert key in msg, f"유효한 키 {key} 가 거절 문구에 없다"
    assert "--repo" in msg, "고칠 방법을 말해야 한다"


def test_main_registers_from_outside_any_git_repo_by_branch_location(mod, monkeypatch, tmp_path):
    """반대편 — git 저장소 밖에서 불러도 막지 않는다. 브랜치가 한 등록 저장소에만 있으면 그 키로 보낸다(이슈 #1709).

    여기까지 막으면 임의 디렉토리에서 부른 세션이 등록을 못 해 손 머지로
    새고, 그 손 머지가 워크트리 백업을 통째로 빠뜨린다(#170 그 자체)."""
    edge, claude = _two_registered(monkeypatch, tmp_path)
    _git(claude, "branch", "b")
    plain = tmp_path / "plain"
    plain.mkdir()
    monkeypatch.chdir(plain)
    q = _capture(mod, monkeypatch, ["x", "7", "b", "--green", "초록"])
    assert q["repo"] == ["claude"], "기본값(edge)이 아니라 브랜치가 있는 저장소다"


def test_main_refuses_outside_any_git_repo_when_nothing_can_be_measured(mod, monkeypatch, tmp_path):
    """git 밖인데 브랜치 소재로도 못 골랐으면(등록 경로가 가짜라 못 잼) 기본값으로 보내지 않고 거절한다(이슈 #20179).
    종료는 등록 안 된 저장소 거절과 같은 꼴(`sys.exit(글)` — 종료코드 1)이다."""
    plain = tmp_path / "plain"
    plain.mkdir()
    monkeypatch.chdir(plain)
    _no_send(monkeypatch)
    with pytest.raises(SystemExit) as e:
        mod.main(["x", "7", "b", "--green", "초록"])
    assert isinstance(e.value.code, str), "등록 안 된 저장소 거절과 같은 종료(글 → 1)"
    assert str(e.value) == "저장소 폴더가 아니다 — 머지할 저장소의 워크트리에서 부르거나 --repo <키> 를 준다"


def test_main_outside_any_git_repo_passes_with_repo_flag(mod, monkeypatch, tmp_path):
    """반대편 — git 밖이어도 `--repo` 를 주면 그 키로 보낸다."""
    plain = tmp_path / "plain"
    plain.mkdir()
    monkeypatch.chdir(plain)
    q = _capture(mod, monkeypatch, ["x", "7", "b", "--green", "초록", "--repo", "claude"])
    assert q["repo"] == ["claude"]


# ── 브랜치 소재로 판별(이슈 #1709) ─────────────────────────────────────────
# claude-home 이슈 세션도 EdgeSquare 에서 발사되고, 작업 폴더 밖으로 간 cd 는 매 호출 되돌아간다 — cwd 는 늘
# EdgeSquare 였다. 그래서 `--repo` 가 없으면 cwd 가 아니라 브랜치가 사는 등록 저장소로 고른다.

def _two_registered(monkeypatch, tmp_path):
    """edge·claude 두 등록 행을 진짜 임시 저장소로 돌린다 → (edge, claude) 경로."""
    edge, claude = _repo(tmp_path / "edge"), _repo(tmp_path / "claude")
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(edge))
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(claude))
    return edge, claude


def _no_send(monkeypatch):
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")

    def _no(req, timeout=0):
        raise AssertionError("전송하면 안 된다")
    monkeypatch.setattr(urllib.request, "urlopen", _no)


def test_main_picks_the_repo_that_has_the_branch_over_cwd(mod, monkeypatch, tmp_path, capsys):
    """#1426 재현 — cwd 는 edge 체크아웃인데 브랜치는 claude 에만 있다 → claude 로 보내고 stderr 에 한 줄."""
    edge, claude = _two_registered(monkeypatch, tmp_path)
    _git(claude, "branch", "i1426-x")
    monkeypatch.chdir(edge)
    q = _capture(mod, monkeypatch, ["x", "7", "i1426-x", "--green", "초록"])
    assert q["repo"] == ["claude"]
    err = capsys.readouterr().err
    assert "cwd 는 edge" in err and "claude 로 등록한다" in err, err


def test_main_says_nothing_when_cwd_and_branch_agree(mod, monkeypatch, tmp_path, capsys):
    edge, _claude = _two_registered(monkeypatch, tmp_path)
    _git(edge, "branch", "b")
    monkeypatch.chdir(edge)
    q = _capture(mod, monkeypatch, ["x", "7", "b", "--green", "초록"])
    assert q["repo"] == ["edge"] and "cwd 는" not in capsys.readouterr().err


def test_main_refuses_when_the_branch_is_in_two_repos(mod, monkeypatch, tmp_path):
    edge, claude = _two_registered(monkeypatch, tmp_path)
    _git(edge, "branch", "b")
    _git(claude, "branch", "b")
    monkeypatch.chdir(edge)
    _no_send(monkeypatch)
    with pytest.raises(SystemExit) as e:
        mod.main(["x", "7", "b", "--green", "초록"])
    msg = str(e.value)
    assert "edge" in msg and "claude" in msg and "--repo" in msg, msg


def test_main_refuses_when_no_registered_repo_has_the_branch(mod, monkeypatch, tmp_path):
    edge, _claude = _two_registered(monkeypatch, tmp_path)
    monkeypatch.chdir(edge)
    _no_send(monkeypatch)
    with pytest.raises(SystemExit) as e:
        mod.main(["x", "7", "nowhere", "--green", "초록"])
    msg = str(e.value)
    assert "nowhere" in msg and "없다" in msg and "--repo" in msg, msg
    for key in config.MERGE_REPOS:
        assert key in msg


def test_main_falls_back_to_cwd_when_some_repo_cannot_be_measured(mod, monkeypatch, tmp_path):
    """어디에도 「있다」가 없고 하나라도 「못 쟀다」면 판정하지 않는다 — cwd 판별로 보내고 서버가 다시 잰다."""
    edge, _claude = _two_registered(monkeypatch, tmp_path)
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(tmp_path / "gone"))
    monkeypatch.chdir(edge)
    q = _capture(mod, monkeypatch, ["x", "7", "b", "--green", "초록"])
    assert q["repo"] == ["edge"]


def test_branch_state_tells_absent_from_unknown(mod, tmp_path, monkeypatch):
    a = _repo(tmp_path / "a")
    _git(a, "branch", "b")
    assert mod.branch_state(str(a), "b") == "present"
    assert mod.branch_state(str(a), "nope") == "absent"
    assert mod.branch_state(str(tmp_path / "gone"), "b") == "unknown"
    assert mod.branch_state("", "b") == "unknown"
    plain = tmp_path / "plain"
    plain.mkdir()
    assert mod.branch_state(str(plain), "b") == "unknown", "git 저장소가 아니면(rc 128) 못 쟀다"

    def _slow(*a, **kw):
        raise subprocess.TimeoutExpired(a[0], kw.get("timeout"))
    monkeypatch.setattr(mod.subprocess, "run", _slow)
    assert mod.branch_state(str(a), "b") == "unknown"


# ── 실행기 머신(팀 모드, 룰링 T17b) ─────────────────────────────────────────
# 실행기 머신에는 콘솔 DB 가 없어 `MERGE_REPOS` 가 비어 있다. 그때 키는 서버(팀 콘솔 등록 표)가 재고, cwd 판별은
# 실행기 설정 `[repos]` 로 한다. 콘솔 등록부가 있는 머신(개인 모드)은 위의 거절이 그대로다.

def _executor_conf(monkeypatch, tmp_path, repos):
    lines = ['console = "https://team.invalid"', 'token = "wde_x"', "[repos]"]
    lines += [f'{k} = "{v}"' for k, v in repos.items()]
    p = tmp_path / "executor.toml"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    monkeypatch.setattr(config, "EXECUTOR_CONF_PATH", str(p))


def test_main_without_local_registry_leaves_repo_key_to_server(mod, monkeypatch):
    """실행기 머신 — 모르는 키라고 미리 막지 않고 서버에 보낸다(서버가 등록 표로 400 을 낸다)."""
    monkeypatch.setattr(mod, "MERGE_REPOS", {})
    q = _capture(mod, monkeypatch, ["x", "7", "b", "--green", "초록", "--repo", "demo"])
    assert q["repo"] == ["demo"]




# ── 발행 빠른 검사(이슈 #20102) ─────────────────────────────────────────────
# 머지 게이트의 발행 레인이 개인 리터럴·고객사 이름으로 빨강을 내 큐가 두 번 섰다(큐 2325·2329). 관제소 저장소
# 등록이면 보내기 전에 바꾼 파일만 잰다. 이 파일도 발행 트리라 견본은 조각을 이어 짓는다.

PRIV_IP = ".".join(("10", "20", "30", "40"))
CUSTOMER = "Zor" + "ban"                                   # 지어낸 고객사 이름


@pytest.fixture
def quiet_site(monkeypatch, tmp_path):
    """고객사 목록은 임시 파일, 이 머신의 신원 값은 읽지 않는다."""
    import pubgate
    names = tmp_path / "names.txt"
    names.write_text(CUSTOMER + "\n", encoding="utf-8")
    monkeypatch.setattr(pubgate, "_site_customer_file", lambda: str(names))
    monkeypatch.setattr(pubgate, "local_values", lambda root=None: [])
    return names


def _branch_repo(tmp_path, files, prefix="", delete=()):
    """main 에 `keep.py`·`gone.py`, 브랜치 `feat` 에 `files` 를 더하고 `delete` 를 지운 저장소 → 경로."""
    repo = _repo(tmp_path / "wdrepo")
    pre = repo / prefix if prefix else repo
    pre.mkdir(parents=True, exist_ok=True)
    for n in ("keep.py", "gone.py"):
        (pre / n).write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    _git(repo, "checkout", "-qb", "feat")
    for rel, text in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    for rel in delete:
        (repo / rel).unlink()
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "feat")
    _git(repo, "checkout", "-q", "main")
    return repo


def test_precheck_reports_changed_file_hits_from_branch_tip(mod, tmp_path, quiet_site):
    """브랜치 끝의 글을 잰다(체크아웃은 main) — 지운 파일·발행 제외 자리·안 바꾼 파일은 안 본다."""
    repo = _branch_repo(tmp_path, {"lit.py": f"x = 1\nH = '{PRIV_IP}'\n", "clean.py": "y = 2\n",
                                   f"docs/{CUSTOMER}.md": "깨끗\n", "c.md": f"site {CUSTOMER}\n",
                                   "specs/s.md": f"{PRIV_IP}\n"}, delete=("gone.py",))
    (repo / "keep.py").write_text(f"{PRIV_IP}\n", encoding="utf-8")      # 작업 트리의 안 바꾼 파일 — 안 본다
    got = mod.publish_precheck({"path": str(repo), "base": "main"}, "feat", "")
    assert got == ["lit.py:2 · priv_ip", "c.md:1 · customer", f"docs/{CUSTOMER}.md:0 · customer"]


def test_precheck_clean_branch_and_unmeasurable(mod, tmp_path, quiet_site):
    repo = _branch_repo(tmp_path, {"clean.py": "y = 2\n"})
    spec = {"path": str(repo), "base": "main"}
    assert mod.publish_precheck(spec, "feat", "") == []
    assert mod.publish_precheck(spec, "no-such-branch", "") is None
    assert mod.publish_precheck({"path": str(tmp_path / "nope"), "base": "main"}, "feat", "") is None


def test_precheck_only_looks_inside_console_dir_and_honours_team_literals(mod, tmp_path, quiet_site):
    """관제소 디렉터리가 레포 안 하위 자리면 그 밖은 안 보고 접두를 뗀 경로로 잰다. 플러그인의 팀 공용 글자는 브랜치
    끝의 `plugin.py` 에서 읽어 그 안에서만 받는다."""
    pre = "tools/wd"
    repo = _branch_repo(tmp_path, {
        "outside.py": f"{PRIV_IP}\n",
        f"{pre}/plugins/teamy/plugin.py": f"TEAM_LITERALS = frozenset({{{PRIV_IP!r}}})\n",
        f"{pre}/plugins/teamy/svc.py": f"{PRIV_IP}\n",
        f"{pre}/plugins/other/svc.py": f"{PRIV_IP}\n"}, prefix=pre)
    got = mod.publish_precheck({"path": str(repo), "base": "main"}, "feat", pre)
    assert got == ["plugins/other/svc.py:1 · priv_ip"]


def test_console_prefix_only_for_this_console_repo(mod, tmp_path):
    """이 CLI 가 든 트리의 저장소일 때만 접두를 준다 — 다른 저장소(EdgeSquare 등)엔 None."""
    assert mod.console_prefix({"path": str(_repo(tmp_path / "other")), "base": "main"}) is None
    assert mod.console_prefix({"path": "/nonexistent/x"}) is None and mod.console_prefix(None) is None
    if mod.git_common_dir(mod.ROOT):
        assert mod.console_prefix({"path": mod.ROOT}) is not None


def test_main_refuses_registration_on_hits_without_printing_text(mod, monkeypatch, tmp_path, quiet_site, capsys):
    repo = _branch_repo(tmp_path, {"lit.py": f"H = '{PRIV_IP}'\n"})
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(repo))
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "base", "main")
    monkeypatch.setattr(mod, "console_prefix", lambda spec: "")
    _no_send(monkeypatch)
    with pytest.raises(SystemExit) as e:
        mod.main(["x", "7", "feat", "--green", "초록", "--repo", "claude"])
    assert e.value.code == 1
    err = capsys.readouterr().err
    assert "등록하지 않았다 — 바꾼 파일에 발행 게이트가 걸 글자가 있다(1곳):" in err
    assert "lit.py:1 · priv_ip" in err and "{wd_dir}" in err
    assert PRIV_IP not in err


def test_main_sends_when_clean_or_not_the_console_repo(mod, monkeypatch, tmp_path, quiet_site):
    repo = _branch_repo(tmp_path, {"lit.py": f"H = '{PRIV_IP}'\n"})
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(repo))
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "base", "main")
    # 관제소 저장소가 아니면(접두 None) 적중이 있어도 검사 없이 보낸다.
    monkeypatch.setattr(mod, "console_prefix", lambda spec: None)
    assert _capture(mod, monkeypatch, ["x", "7", "feat", "--green", "초록", "--repo", "claude"])["branch"] == ["feat"]
    clean = _branch_repo(tmp_path / "c", {"ok.py": "y = 2\n"})
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(clean))
    monkeypatch.setattr(mod, "console_prefix", lambda spec: "")
    assert _capture(mod, monkeypatch, ["x", "7", "feat", "--green", "초록", "--repo", "claude"])["branch"] == ["feat"]
