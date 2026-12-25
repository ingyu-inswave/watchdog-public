"""`bin/issue-new` — 세션이 관제소 이슈를 새로 여는 길(이슈 #164).

무인 배치가 밤중에 처음 발견한 실패에는 부모 이슈가 없어 `issue-followup`
을 쓸 수 없다. 이 CLI 가 없으면 세션이 curl 로 토큰을 직접 조립하게 되고,
그게 곧 토큰이 명령줄에 실리는 자리다.

여기서 재는 것은 **인자 파싱과 번호 회수**다 — 실제 POST 는 `issue-log`
계열과 같은 이유로 안 태운다(라이브 검증은 배포 단계)."""
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys

import pytest

import console
import issues
import tracker
import ui
from helpers import LiveConsole

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load():
    path = os.path.join(ROOT, "bin", "issue-new")
    spec = importlib.util.spec_from_loader(
        "issue_new_cli", importlib.machinery.SourceFileLoader(
            "issue_new_cli", path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["issue_new_cli"] = mod
    spec.loader.exec_module(mod)
    return mod


cli = _load()


def test_title_only():
    assert cli.parse_args(["제목", "--size", "M"]) == (
        "제목", "", "", "M", "", [], "")


def test_missing_size_is_an_error():
    """--size 가 없으면 usage 로 안 죽고 조용한 M 도 아니다 — 서버 게이트는
    curl 우회를 막는 최종선이고, CLI 는 사람이 읽을 이유를 여기서 미리
    말하는 자리다(이슈 #703 크기 게이트)."""
    assert cli.parse_args(["제목"])[-1] == (
        "--size 가 필요하다 — S(반나절) · M(하루) · L(이틀+) 중 하나.\n"
        "크기가 비면 판정 큐에서 이 이슈의 순서를 매길 수 없다.")


def test_bad_size_is_an_error():
    assert "S·M·L" in cli.parse_args(["제목", "--size", "XL"])[-1]


def test_body_and_tags():
    title, body, tags, size, _owner, _deps, err = cli.parse_args(
        ["제목", "--body", "본문", "--tags", "야간,테스트", "--size", "S"])
    assert (title, body, tags, size, err) == ("제목", "본문", "야간,테스트", "S", "")


def test_body_file(tmp_path):
    f = tmp_path / "b.md"
    f.write_text("레인 tail 발췌\n", encoding="utf-8")
    title, body, _tags, _size, _owner, _deps, err = cli.parse_args(
        ["제목", "--body-file", str(f), "--size", "M"])
    assert err == ""
    assert (title, body) == ("제목", "레인 tail 발췌\n")


def test_body_and_body_file_together_is_an_error(tmp_path):
    """둘 다 주면 어느 쪽이 이겼는지가 조용한 사실이 된다 — 무인 호출에서
    그건 본문이 통째로 빈 이슈로 나타난다."""
    f = tmp_path / "b.md"
    f.write_text("x", encoding="utf-8")
    *_, err = cli.parse_args(["제목", "--body", "y",
                             "--body-file", str(f)])
    assert "같이 못 쓴다" in err


def test_missing_body_file_is_an_error():
    *_, err = cli.parse_args(["제목", "--body-file", "/no/such/file"])
    assert "본문 파일을 못 읽었다" in err


def test_empty_title_is_an_error():
    assert cli.parse_args(["   "])[-1] == "제목이 비었다"
    assert cli.parse_args([])[-1] == "제목이 비었다"


def test_unknown_option_is_an_error():
    assert "모르는 옵션" in cli.parse_args(["제목", "--nope"])[-1]


def test_two_titles_is_an_error():
    """따옴표를 잊은 호출(`issue-new 야간 풀테스트 실패`)이 제목 첫 낱말만
    담긴 이슈로 조용히 서면, 목록에서 무슨 이슈인지 알 수 없다."""
    assert "제목이 둘이다" in cli.parse_args(["야간", "풀테스트"])[-1]


def test_option_without_value_is_an_error():
    assert cli.parse_args(["제목", "--body"])[-1] == "--body 에 값이 없다"


# --owner·--dep 파서 단위 테스트는 tests/test_owner_gate.py 에 있다(이슈 #703
# — 그 파일이 owner 불변식 전체를 한곳에 모은다, create·update 게이트와 같이).


def test_issue_number_is_read_from_the_redirect():
    """번호가 실려 오는 자리는 302 의 `Location` 이다."""
    assert cli._ADDED_RE.search("/issues?added=417").group(1) == "417"
    assert cli._ADDED_RE.search("/issues?back=%2F&added=8").group(1) == "8"
    assert cli._ADDED_RE.search("/issues") is None


def test_main_prints_number_and_url(monkeypatch, capsys, tmp_path):
    """성공 출력은 `#<번호> <URL>` — 뒤 단계(`issue-report`·`notify --url`)
    가 그대로 받아 쓴다."""
    class _Resp:
        headers = {"Location": "/issues?added=42"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")
    sent = {}

    class _Opener:
        def open(self, req, timeout=None):
            sent["url"] = req.full_url
            sent["data"] = req.data.decode("utf-8")
            return _Resp()

    monkeypatch.setattr(cli.urllib.request, "build_opener",
                        lambda *a: _Opener())

    cli.main(["issue-new", "야간 풀테스트 실패 2026-08-25", "--body", "본문",
             "--size", "M"])

    out = capsys.readouterr().out.strip()
    assert out == "#42 http://ops.example/issues/42"
    assert sent["url"] == "http://ops.example/issues/new"
    assert "token=tok" in sent["data"]
    assert "size=M" in sent["data"]


# ── owner/dep PATCH 실패는 loudly(수리 라운드 2, 독립 리뷰 Important) ──────
# `_apply_owner_dep`(등록 뒤 별도 PATCH)의 네트워크 경로는 이 파일에 테스트가
# 전혀 없었다 — `test_issue262.py`(bin/issue-followup 의 같은 함수)가 이미
# 쓰던 "두 번째 urlopen 호출을 몽키패치해 main() 을 실제로 태운다" 방식을
# 그대로 옮긴다. `issue-new` 는 생성 호출이 `build_opener`(커스텀 오프너)를
# 쓰고 `_apply_owner_dep` 은 `urlopen` 을 직접 쓰는 서로 다른 층이라, 성공할
# 생성 호출은 `build_opener` 를, 실패할 PATCH 는 `urlopen` 을 따로 몽키패치
# 해야 한다.

def test_main_exits_nonzero_and_warns_on_stderr_when_owner_dep_patch_fails(
        monkeypatch, capsys):
    """등록은 성공(#42 는 이미 표준출력 1행에 나갔다)하고 owner/dep PATCH
    가 실패하면: 표준출력은 `#42 URL` 그대로(파이프로 번호만 뽑는
    `iid=$(issue-new … | head -1)` 계약을 안 깬다), 경고는 표준에러로,
    종료코드는 0 이 아니다. 이게 안 지켜지면 `--dep` 없는 이슈가 깨끗한
    행처럼 보여 triage chip 이 🟢 준비로 계산되고 Task 9 자동발사가 선행
    미완인 일에 세션을 붙인다."""
    class _Resp:
        headers = {"Location": "/issues?added=42"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class _Opener:
        def open(self, req, timeout=None):
            return _Resp()

    monkeypatch.setattr(cli.urllib.request, "build_opener",
                        lambda *a: _Opener())

    def fake_urlopen(req, timeout=None):
        raise cli.urllib.error.HTTPError(
            req.full_url, 400, "Bad Request", {},
            io.BytesIO(json.dumps(
                {"error": "--dep 은 이슈 번호다: abc"}).encode("utf-8")))
    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)

    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")

    with pytest.raises(SystemExit) as e:
        cli.main(["issue-new", "제목", "--size", "M", "--dep", "367"])
    assert e.value.code != 0

    captured = capsys.readouterr()
    assert captured.out.strip() == "#42 http://ops.example/issues/42"
    assert "owner/dep 반영 실패" in captured.err
    assert "--dep 은 이슈 번호다" in captured.err  # 서버 사유 그대로
    assert "issue set 42" in captured.err          # 되짚을 명령이 실린다


def test_main_exits_zero_when_owner_dep_patch_succeeds(monkeypatch):
    """성공한 PATCH 는 종료코드를 안 바꾼다 — 실패 전용 회귀 방지. PATCH
    가 실제로 불렸는지도 잰다 — 안 그러면 "호출 자체가 스킵돼도 예외만
    없으면 통과"하는 무른 그물이 된다."""
    class _Resp:
        headers = {"Location": "/issues?added=42"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class _PatchResp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):                 # 실제 응답처럼 본문이 있다(이슈 #1795 — CLI 가 안내 줄을 읽는다)
            return b"{}"

    class _Opener:
        def open(self, req, timeout=None):
            return _Resp()

    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append(req.full_url)
        return _PatchResp()

    monkeypatch.setattr(cli.urllib.request, "build_opener",
                        lambda *a: _Opener())
    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")

    cli.main(["issue-new", "제목", "--size", "M", "--owner", "me"])  # 예외 없음
    assert calls == ["http://ops.example/api/issues/42"]


def test_owner_claude_fold_notice_lands_on_stderr_not_stdout(monkeypatch,
                                                              capsys):
    """수리 라운드 3(재검토 지적) — round 2 가 옮긴 "제안으로 접혔다" 안내의
    새 위치(표준에러)를 못 박는 테스트가 없었다. `--owner me` 를 쓰는 위
    성공 테스트는 이 분기(`if owner == "claude":`)를 아예 안 탄다."""
    class _Resp:
        headers = {"Location": "/issues?added=42"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class _PatchResp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):                 # 실제 응답처럼 본문이 있다(이슈 #1795 — CLI 가 안내 줄을 읽는다)
            return b"{}"

    class _Opener:
        def open(self, req, timeout=None):
            return _Resp()

    monkeypatch.setattr(cli.urllib.request, "build_opener",
                        lambda *a: _Opener())
    monkeypatch.setattr(cli.urllib.request, "urlopen",
                        lambda req, timeout=None: _PatchResp())
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")

    cli.main(["issue-new", "제목", "--size", "M", "--owner", "claude"])

    captured = capsys.readouterr()
    assert captured.out.strip() == "#42 http://ops.example/issues/42"
    assert "제안으로 접혔다" in captured.err


def test_main_fails_loudly_when_the_number_is_missing(monkeypatch):
    """등록됐는지 모르는 채로 성공처럼 끝내면 부르는 쪽이 없는 번호로 다음
    단계를 진행한다(그 번호로 `issue-log` 를 치면 조용히 404 다)."""
    class _Resp:
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class _Opener:
        def open(self, req, timeout=None):
            return _Resp()

    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setattr(cli.urllib.request, "build_opener",
                        lambda *a: _Opener())
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-new", "제목", "--size", "M"])
    assert "이슈 번호를 못 읽었다" in str(e.value)


def test_no_token_refuses(monkeypatch):
    monkeypatch.setenv("WATCHDOG_TOKEN", "")
    monkeypatch.delenv("WATCHDOG_TOKEN", raising=False)
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-new", "제목", "--size", "M"])
    assert "토큰이 없다" in str(e.value)


# ── --now(이슈 #768 판 밖 발견 즉시 발사) ───────────────────────────────

def test_split_now_takes_the_flag_anywhere():
    assert cli.split_now(["제목", "--now", "--size", "S"]) == (
        ["제목", "--size", "S"], True)
    assert cli.split_now(["--now", "제목", "--size", "S"]) == (
        ["제목", "--size", "S"], True)
    assert cli.split_now(["제목", "--size", "S"]) == (["제목", "--size", "S"], False)


def test_split_now_leaves_an_option_value_alone():
    """본문이 우연히 「--now」인 호출이 발사로 둔갑하면 안 된다."""
    assert cli.split_now(["제목", "--body", "--now", "--size", "S"]) == (
        ["제목", "--body", "--now", "--size", "S"], False)
    assert cli.split_now(["제목", "--tags", "--now", "--size", "S", "--now"]) == (
        ["제목", "--tags", "--now", "--size", "S"], True)


def test_parse_args_shape_is_unchanged():
    """7-튜플에 테스트 여럿이 매여 있다 — --now 는 앞단에서 뗀다."""
    assert cli.parse_args(["제목", "--size", "S"]) == (
        "제목", "", "", "S", "", [], "")


def test_now_error():
    assert cli.now_error("S", "", []) == ""
    assert "--size S 에만" in cli.now_error("M", "", [])
    assert "--size S 에만" in cli.now_error("L", "", [])
    assert "--owner·--dep" in cli.now_error("S", "me", [])
    assert "--owner·--dep" in cli.now_error("S", "claude", [])
    assert "--owner·--dep" in cli.now_error("S", "", [367])


def _registered(monkeypatch, iid=42):
    """등록 호출(커스텀 오프너)을 성공시키고, 등록 요청 URL 을 모은다."""
    urls = []

    class _Resp:
        headers = {"Location": f"/issues?added={iid}"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class _Opener:
        def open(self, req, timeout=None):
            urls.append(req.full_url)
            return _Resp()

    monkeypatch.setattr(cli.urllib.request, "build_opener",
                        lambda *a: _Opener())
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")
    return urls


def test_now_with_a_non_s_size_registers_nothing(monkeypatch):
    urls = _registered(monkeypatch)
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-new", "제목", "--size", "M", "--now"])
    assert "--size S 에만" in str(e.value.code) and "usage:" in str(e.value.code)
    assert urls == []


def test_now_with_owner_registers_nothing(monkeypatch):
    urls = _registered(monkeypatch)
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-new", "제목", "--size", "S", "--owner", "me", "--now"])
    assert "--owner·--dep" in str(e.value.code) and urls == []


def test_now_spawns_after_registering_and_prints_the_server_line(
        monkeypatch, capsys):
    _registered(monkeypatch)
    calls = []

    class _Spawned:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return "launched · deadbeef (판 밖 즉시 발사)\n".encode()

    def fake_urlopen(req, timeout=None):
        calls.append((req.full_url, req.get_method(), dict(req.header_items())))
        return _Spawned()
    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "cafe0001-aaaa-bbbb")
    cli.main(["issue-new", "판 밖 발견", "--size", "S", "--now"])  # 예외 없음 = 0
    assert capsys.readouterr().out.splitlines() == [
        "#42 http://ops.example/issues/42",
        "launched · deadbeef (판 밖 즉시 발사)"]
    url, method, headers = calls[0]
    assert (url, method) == ("http://ops.example/issues/42/spawn", "POST")
    assert headers["X-watchdog-token"] == "tok"
    assert headers["X-watchdog-session"] == "cafe0001"
    assert headers["X-watchdog-src"] == "cli:issue-new"


def test_now_prints_a_refusal_and_still_exits_zero(monkeypatch, capsys):
    """등록은 이미 사실이다 — 발사 거절을 비정상 종료로 내면 재등록을 부른다."""
    _registered(monkeypatch)

    def fake_urlopen(req, timeout=None):
        raise cli.urllib.error.HTTPError(
            req.full_url, 409, "Conflict", {}, io.BytesIO(
                "not-launched: S 크기가 아니다(#42 M) — 판 밖 발사는 S 만 "
                "띄운다 — 아무것도 안 바꿨다".encode()))
    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    cli.main(["issue-new", "제목", "--size", "S", "--now"])
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "#42 http://ops.example/issues/42"
    assert out[1].startswith("not-launched: S 크기가 아니다")


def test_now_unreachable_console_still_exits_zero(monkeypatch, capsys):
    _registered(monkeypatch)

    def fake_urlopen(req, timeout=None):
        raise cli.urllib.error.URLError("refused")
    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    cli.main(["issue-new", "제목", "--size", "S", "--now"])
    out = capsys.readouterr().out.splitlines()
    assert out[1].startswith("not-launched: 관제소에 닿지 못했다")
    assert "#42 는 등록됐다" in out[1]


# ── 접면 리뷰 수리(이슈 #768) F10 — 타임아웃은 90초·"unknown" 줄 ──────────

def test_now_reports_not_confirmed_on_a_timeout(monkeypatch, capsys):
    """서버 응답을 90초 안에 못 받으면(bare `TimeoutError`) 등록은 그대로
    두고 둘째 줄로만 말한다 — 등록 성공과 발사 결과는 별개 사실이라 종료는
    여전히 정상이다(예외 없음 = 0, 재시도를 부르는 비정상 종료를 안 낸다)."""
    _registered(monkeypatch)

    def fake_urlopen(req, timeout=None):
        raise TimeoutError("timed out")
    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    cli.main(["issue-new", "제목", "--size", "S", "--now"])
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "#42 http://ops.example/issues/42"
    assert out[1].startswith("not-confirmed:")
    assert "#42 는 등록됐고" in out[1]


# ── 최종 리뷰 FR-M1 — 두 갈래(전달 안 됨 vs 응답 불명) ────────────────────

def test_urlerror_wrapped_timeout_is_not_launched(monkeypatch, capsys):
    """연결·송신 단계에서 감싸인 타임아웃(`URLError(reason=TimeoutError())`)
    은 요청이 전달됐는지조차 모르는 게 아니라 **안 갔다**는 뜻이다 —
    `urllib` 은 `h.request()`(송신) 실패만 `URLError` 로 감싸므로 `not-launched`
    다(F10 의 URLError-타임아웃→not-confirmed 판단을 뒤집는다)."""
    _registered(monkeypatch)

    def fake_urlopen(req, timeout=None):
        raise cli.urllib.error.URLError(TimeoutError("timed out"))
    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    cli.main(["issue-new", "제목", "--size", "S", "--now"])
    out = capsys.readouterr().out.splitlines()
    assert out[1].startswith("not-launched: 관제소에 닿지 못했다")
    assert "#42 는 등록됐다" in out[1]


def test_remote_disconnected_after_send_is_not_confirmed(monkeypatch, capsys):
    """요청을 보낸 **뒤** 서버가 연결을 끊으면(`http.client.RemoteDisconnected`)
    응답 불명이다 — `urllib` 은 응답을 기다리는 단계의 실패를 `URLError` 로
    감싸지 않으므로 이 예외는 그대로 올라온다."""
    _registered(monkeypatch)

    def fake_urlopen(req, timeout=None):
        raise cli.http.client.RemoteDisconnected(
            "Remote end closed connection without response")
    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    cli.main(["issue-new", "제목", "--size", "S", "--now"])
    out = capsys.readouterr().out.splitlines()
    assert out[1].startswith("not-confirmed:")
    assert "#42 는 등록됐고" in out[1]


def test_incomplete_read_after_send_is_not_confirmed(monkeypatch, capsys):
    """응답 본문을 읽던 중 연결이 끊기면(`http.client.IncompleteRead`)도
    같은 쪽이다 — 서버가 뭘 했는지는 모른 채 끝난다."""
    _registered(monkeypatch)

    def fake_urlopen(req, timeout=None):
        raise cli.http.client.IncompleteRead(b"")
    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    cli.main(["issue-new", "제목", "--size", "S", "--now"])
    out = capsys.readouterr().out.splitlines()
    assert out[1].startswith("not-confirmed:")


def test_unexpected_exception_from_spawn_is_not_confirmed_and_exits_zero(
        monkeypatch, capsys):
    """등록 뒤엔 예상 못 한 예외도 종료코드를 흔들면 안 된다(spec §5) —
    catch-all 이 `not-confirmed` 로 접어 `SystemExit` 없이 끝난다."""
    _registered(monkeypatch)

    def fake_urlopen(req, timeout=None):
        raise RuntimeError("boom")
    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    cli.main(["issue-new", "제목", "--size", "S", "--now"])   # SystemExit 없음
    out = capsys.readouterr().out.splitlines()
    assert out[1].startswith("not-confirmed:")


# ── 재수리(최종 리뷰 재검토) Minor 2 — HTTPError 본문 읽기 실패 ─────────

def test_http_error_body_read_failure_falls_back_to_status_code(
        monkeypatch, capsys):
    """4xx/5xx 응답 본문을 읽다가 연결이 끊기면(`IncompleteRead` 등) 그
    예외가 catch 절 밖으로 새면 안 된다 — `#<n>` 줄이 이미 찍힌 뒤라
    크래시하면 등록 성공이 종료코드에 안 반영된다(spec §5). 상태 코드만
    으로 접는다."""
    _registered(monkeypatch)

    class _BoomFP:
        def read(self, *a, **kw):
            raise cli.http.client.IncompleteRead(b"")

        def close(self):
            pass

    def fake_urlopen(req, timeout=None):
        raise cli.urllib.error.HTTPError(
            req.full_url, 500, "Server Error", {}, _BoomFP())
    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    cli.main(["issue-new", "제목", "--size", "S", "--now"])   # 크래시 없음
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "#42 http://ops.example/issues/42"
    assert out[1] == "not-launched: HTTP 500 — #42 는 등록됐다"


def test_without_now_there_is_no_spawn_call(monkeypatch, capsys):
    _registered(monkeypatch)

    def no_call(*a, **k):
        raise AssertionError("--now 없이 spawn 을 불렀다")
    monkeypatch.setattr(cli.urllib.request, "urlopen", no_call)
    cli.main(["issue-new", "제목", "--size", "S"])
    assert capsys.readouterr().out.strip() == "#42 http://ops.example/issues/42"


# ── --parent(이슈 #841 spec 11.4 — 조정자가 조각을 부모 밑에 만든다) ────────

def test_split_parent_reads_a_number_with_or_without_hash():
    assert cli.split_parent(["제목", "--parent", "12", "--size", "S"]) == (
        ["제목", "--size", "S"], 12, "")
    assert cli.split_parent(["--parent", "#12", "제목", "--size", "S"]) == (
        ["제목", "--size", "S"], 12, "")
    assert cli.split_parent(["제목", "--size", "S"]) == (
        ["제목", "--size", "S"], None, "")


@pytest.mark.parametrize("bad", ["x", "", "#", "##12", "1.5", "-3", "12a", "٣"])
def test_split_parent_rejects_a_value_that_is_not_an_issue_number(bad):
    rest, parent, err = cli.split_parent(["제목", "--parent", bad, "--size", "S"])
    assert parent is None and "--parent 는 이슈 번호다" in err


def test_split_parent_without_a_value_or_given_twice_is_an_error():
    assert "--parent 에 값이 없다" in cli.split_parent(["제목", "--parent"])[2]
    assert "--parent 가 둘이다" in cli.split_parent(
        ["제목", "--parent", "5", "--parent", "6"])[2]


def test_split_parent_leaves_an_option_value_alone():
    """본문이 우연히 「--parent」인 호출이 부모 지정으로 둔갑하면 안 된다."""
    args = ["제목", "--body", "--parent", "--size", "S"]
    assert cli.split_parent(args) == (args, None, "")
    assert cli.split_parent(["제목", "--tags", "--parent", "--parent", "7"]) == (
        ["제목", "--tags", "--parent"], 7, "")


def test_parent_is_a_value_option_for_split_now_too():
    """`--parent --now` 의 값 자리 「--now」는 플래그가 아니다(VALUE_OPTS 가 둘의 공용 목록)."""
    assert "--parent" in cli.VALUE_OPTS
    assert cli.split_now(["제목", "--parent", "--now", "--size", "S"]) == (
        ["제목", "--parent", "--now", "--size", "S"], False)


def test_parse_args_shape_is_unchanged_by_parent():
    """--parent 는 앞단에서 뗀다 — 7-튜플 모양과 parse_args 의 옵션 해석은 그대로다."""
    assert cli.parse_args(["제목", "--size", "S"]) == ("제목", "", "", "S", "", [], "")
    rest, parent, err = cli.split_parent(["제목", "--parent", "12", "--tags", "a", "--size", "S"])
    assert (parent, err) == (12, "")
    assert cli.parse_args(rest) == ("제목", "", "a", "S", "", [], "")


class _Reply:
    """urlopen 이 돌려주는 응답 흉내 — 컨텍스트 매니저 + read()."""

    def __init__(self, raw):
        self._raw = raw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._raw


def _register_capturing(monkeypatch, iid=42):
    """등록 호출(커스텀 오프너)을 성공시키고 (URL, 폼 본문)을 모은다."""
    posts = []

    class _Resp:
        headers = {"Location": f"/issues?added={iid}"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class _Opener:
        def open(self, req, timeout=None):
            posts.append((req.full_url, req.data.decode("utf-8")))
            return _Resp()

    monkeypatch.setattr(cli.urllib.request, "build_opener", lambda *a: _Opener())
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")
    return posts


def _parent_lookup(monkeypatch, reply):
    """부모 미리 보기(GET) 응답을 갈아 끼운다 — reply 가 예외면 던지고, 바이트면 그대로, 그 밖은
    JSON 으로 돌려준다."""
    gets = []

    def fake_urlopen(req, timeout=None):
        gets.append((req.full_url, req.get_method(), dict(req.header_items())))
        if isinstance(reply, BaseException):
            raise reply
        raw = reply if isinstance(reply, bytes) else json.dumps(reply).encode("utf-8")
        return _Reply(raw)
    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    return gets


def test_main_with_parent_looks_the_parent_up_then_registers_with_the_field(monkeypatch, capsys):
    posts = _register_capturing(monkeypatch)
    gets = _parent_lookup(monkeypatch, {"id": 12, "state": "open"})
    cli.main(["issue-new", "조각 하나", "--size", "S", "--parent", "#12", "--tags", "a"])
    assert capsys.readouterr().out.strip() == "#42 http://ops.example/issues/42"
    (url, method, headers), = gets
    assert (url, method) == ("http://ops.example/api/issues/12", "GET")
    assert headers["X-watchdog-token"] == "tok"
    (post_url, data), = posts
    assert post_url == "http://ops.example/issues/new"
    form = cli.urllib.parse.parse_qs(data)
    assert form["parent"] == ["12"] and form["tags"] == ["a"] and form["title"] == ["조각 하나"]
    assert form["size"] == ["S"] and form["token"] == ["tok"]


def test_main_refuses_a_missing_parent_before_registering(monkeypatch):
    posts = _register_capturing(monkeypatch)
    _parent_lookup(monkeypatch, cli.urllib.error.HTTPError(
        "http://ops.example/api/issues/12", 404, "Not Found", {},
        io.BytesIO('{"error": "없는 이슈다: #12"}'.encode())))
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-new", "조각", "--size", "S", "--parent", "12"])
    assert "부모 #12 이 없다" in str(e.value.code) and "등록하지 않았다" in str(e.value.code)
    assert posts == []


def test_main_refuses_a_closed_parent_before_registering(monkeypatch):
    posts = _register_capturing(monkeypatch)
    _parent_lookup(monkeypatch, {"id": 12, "state": "done"})
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-new", "조각", "--size", "S", "--parent", "12"])
    assert "부모 #12 은 닫혔다" in str(e.value.code) and "등록하지 않았다" in str(e.value.code)
    assert posts == []


@pytest.mark.parametrize("make_failure", [
    lambda: cli.urllib.error.URLError("refused"),
    lambda: cli.urllib.error.HTTPError(
        "u", 403, "Forbidden", {}, io.BytesIO('{"error": "토큰 불일치"}'.encode())),
    lambda: cli.urllib.error.HTTPError("u", 500, "Err", {}, io.BytesIO(b"boom")),
    lambda: cli.http.client.IncompleteRead(b""),
], ids=["unreachable", "403", "500", "incomplete-read"])
def test_main_does_not_register_when_the_parent_cannot_be_read(monkeypatch, make_failure):
    posts = _register_capturing(monkeypatch)
    _parent_lookup(monkeypatch, make_failure())
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-new", "조각", "--size", "S", "--parent", "12"])
    assert "부모 #12" in str(e.value.code) and "등록하지 않았다" in str(e.value.code)
    assert posts == []


@pytest.mark.parametrize("reply", [[], "문자열", None])
def test_main_does_not_register_when_the_parent_reply_is_not_an_object(monkeypatch, reply):
    posts = _register_capturing(monkeypatch)
    _parent_lookup(monkeypatch, reply)
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-new", "조각", "--size", "S", "--parent", "12"])
    assert "부모 #12 를 못 읽었다" in str(e.value.code) and "등록하지 않았다" in str(e.value.code)
    assert posts == []


def test_main_does_not_register_when_the_parent_reply_is_not_json(monkeypatch):
    posts = _register_capturing(monkeypatch)
    _parent_lookup(monkeypatch, "<html>점검 중</html>".encode())
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-new", "조각", "--size", "S", "--parent", "12"])
    assert "부모 #12 를 못 읽었다" in str(e.value.code) and posts == []


def test_main_parent_with_a_bad_value_registers_nothing_and_looks_nothing_up(monkeypatch):
    posts = _register_capturing(monkeypatch)
    gets = _parent_lookup(monkeypatch, {"id": 1, "state": "open"})
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-new", "조각", "--size", "S", "--parent", "x"])
    assert "--parent 는 이슈 번호다" in str(e.value.code) and "usage:" in str(e.value.code)
    assert posts == [] and gets == []


def test_main_without_parent_has_no_lookup_and_no_field(monkeypatch, capsys):
    posts = _register_capturing(monkeypatch)

    def no_call(*a, **k):
        raise AssertionError("--parent 없이 부모를 조회했다")
    monkeypatch.setattr(cli.urllib.request, "urlopen", no_call)
    cli.main(["issue-new", "제목", "--size", "S"])
    assert capsys.readouterr().out.strip() == "#42 http://ops.example/issues/42"
    assert "parent" not in posts[0][1]


def test_main_shows_the_reason_when_the_server_refuses_the_parent(monkeypatch):
    """서버가 최종선이다 — 미리 본 뒤 부모가 닫힌 틈새의 400 은 HTML 쪽지로 온다. 쪽지의
    글만 읽어 보여 준다(문서 머리 300자를 찍으면 사유가 안 보인다)."""
    _register_capturing(monkeypatch)
    _parent_lookup(monkeypatch, {"id": 12, "state": "open"})
    page = ui.page("이슈", ui.alert("만들지 않았다", "부모 #12 은 닫혔다 — 닫힌 이슈 밑에 조각을 만들지 않는다",
                                  "부모 번호를 확인해라"))

    class _Opener:
        def open(self, req, timeout=None):
            raise cli.urllib.error.HTTPError(req.full_url, 400, "Bad Request", {},
                                             io.BytesIO(page.encode("utf-8")))
    monkeypatch.setattr(cli.urllib.request, "build_opener", lambda *a: _Opener())
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-new", "조각", "--size", "S", "--parent", "12"])
    msg = str(e.value.code)
    assert msg.startswith("열지 못했다 400: ") and "부모 #12 은 닫혔다" in msg
    assert "<" not in msg and "doctype" not in msg.lower()


def test_a_parent_that_reaches_parse_args_is_loud_not_a_tag():
    """main 은 `split_parent` 로 먼저 뗀다. 순서를 어기고 parse_args 에 직접 넘기면 부모 번호가 태그로
    말없이 박히면 안 된다(`--parent` 는 VALUE_OPTS 라 옛 else 갈래가 tags 로 읽는다)."""
    *_, err = cli.parse_args(["제목", "--size", "S", "--parent", "12"])
    assert "split_parent" in err


def test_reason_of_clips_a_plain_refusal_and_reads_only_the_alert_of_a_page():
    assert cli._reason_of("  짧은 사유  ") == "짧은 사유"
    assert cli._reason_of("가" * 1000) == "가" * 300
    assert cli._reason_of('<div class="alert"><b><span>warning</span> 만들지 않았다</b>'
                          '부모 #1 &amp; 둘<div class="why">확인해라</div></div>') == "부모 #1 & 둘 — 확인해라"
    assert cli._reason_of('<div class="alert"><b>x</b>사유만</div>') == "사유만"


# ── --parent 와 --now 는 같이 못 쓴다(이슈 #841 spec 8 — 조각은 coord-launch 로만 띄운다) ──────

def test_now_error_refuses_a_parent_first():
    assert cli.now_error("S", "", [], 12).startswith(cli.PARENT_NOW_REASON)
    assert "등록하지 않았다" in cli.now_error("S", "", [], 12)
    # 부모 사유가 먼저다 — size·owner·dep 사유가 같이 걸려도(할 일을 알려 주는 쪽이 부모 사유다)
    assert cli.PARENT_NOW_REASON in cli.now_error("M", "me", [367], 12)
    # 부모가 없으면 종전 그대로
    assert cli.now_error("S", "", [], None) == "" and cli.now_error("S", "", []) == ""
    assert "--size S 에만" in cli.now_error("M", "", [], None)


def test_the_cli_and_the_server_say_the_same_reason():
    """bin 은 issues 를 임포트하지 않아 글을 한 벌씩 가진다 — 어긋나면 CLI 가 말하는 사유와 서버의 사유가 갈린다."""
    assert cli.PARENT_NOW_REASON == issues.PARENT_NOW_REASON


@pytest.mark.parametrize("argv", [
    ["조각", "--size", "S", "--parent", "12", "--now"],
    ["--now", "조각", "--size", "S", "--parent", "#12"],
    ["조각", "--parent", "12", "--now", "--size", "M"],        # size 사유보다 부모 사유가 먼저다
    ["조각", "--size", "S", "--parent", "0", "--now"],          # 번호 0 도 「부모가 있다」다
])
def test_main_refuses_a_parent_with_now_before_any_request(monkeypatch, argv):
    posts = _register_capturing(monkeypatch)
    gets = _parent_lookup(monkeypatch, {"id": 12, "state": "open"})
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-new", *argv])
    msg = str(e.value.code)
    assert cli.PARENT_NOW_REASON in msg and "등록하지 않았다" in msg and "usage:" in msg
    assert posts == [] and gets == []                           # 부모 조회도 등록도 안 나간다


def test_registration_form_tells_the_server_about_now(monkeypatch):
    """서버가 최종선이다 — 등록 뒤 발사가 이어진다는 사실을 폼으로 알린다(`now=1`). --now 가 없으면 그 칸이 없다."""
    posts = _register_capturing(monkeypatch)
    monkeypatch.setattr(cli.urllib.request, "urlopen", lambda req, timeout=None: _Reply(b"launched\n"))
    cli.main(["issue-new", "판 밖 발견", "--size", "S", "--now"])
    cli.main(["issue-new", "그냥 등록", "--size", "S"])
    with_now, without = (cli.urllib.parse.parse_qs(d) for _u, d in posts)
    assert with_now["now"] == ["1"] and "now" not in without


# ── 요건 줄(이슈 #1556) — --req·--requester·--recipient ─────────────────────────────

def test_parse_args_req_values():
    ok = lambda *a: cli.split_req(list(a))  # noqa: E731
    assert ok("제목", "--req", "3") == (["제목"], {"req": "3"}, "")
    assert ok("제목", "--req", "#3") == (["제목"], {"req": "3"}, "")
    assert ok("제목", "--req", "none")[1] == {"req": "none"}
    assert ok("제목", "--req", "new")[1] == {"req": "new"}
    for bad in ("abc", "3x", "-1", "", "New", "²", "1234567890"):
        assert "--req 는 요건 번호·none·new" in ok("제목", "--req", bad)[2], bad
    assert ok("제목", "--req")[2] == "--req 에 값이 없다"
    assert ok("제목", "--req", "1", "--req", "2")[2] == "--req 가 둘이다"
    rest, got, err = ok("제목", "--requester", "박상도", "--recipient", "김", "--size", "S")
    assert (rest, got, err) == (["제목", "--size", "S"], {"requester": "박상도", "recipient": "김"}, "")


def test_req_new_passes_without_size_and_others_still_need_it():
    assert cli.parse_args(["제목"], require_size=False)[-1] == ""
    assert cli.parse_args(["제목", "--size", "L"], require_size=False)[3] == "L"
    assert "--size 가 필요하다" in cli.parse_args(["제목"])[-1]
    assert "split_req" in cli.parse_args(["제목", "--size", "S", "--req", "3"])[-1]


def test_req_value_slot_is_not_taken_as_a_flag():
    """값 자리의 「--req」(본문이 우연히 그 글자인 호출)는 떼지 않는다."""
    rest, got, err = cli.split_req(["제목", "--body", "--req", "--size", "S"])
    assert (rest, got, err) == (["제목", "--body", "--req", "--size", "S"], {}, "")


def test_main_sends_req_fields(monkeypatch):
    urls = _registered(monkeypatch)
    sent = {}
    orig = cli.cli_request

    def spy(name, path, **kw):
        sent["data"] = (kw.get("data") or b"").decode("utf-8")
        return orig(name, path, **kw)
    monkeypatch.setattr(cli, "cli_request", spy)
    cli.main(["issue-new", "제목", "--size", "S", "--req", "7", "--requester", "박상도", "--recipient", "김"])
    assert urls and "req=7" in sent["data"] and "requester=" in sent["data"] and "recipient=" in sent["data"]


def test_main_req_new_without_size_is_sent_and_with_now_refused(monkeypatch):
    urls = _registered(monkeypatch)
    cli.main(["issue-new", "제목", "--req", "new"])
    assert len(urls) == 1
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-new", "제목", "--req", "new", "--now"])
    assert "같이 못 쓴다" in str(e.value.code) and len(urls) == 1


def test_main_without_req_sends_no_req_field(monkeypatch):
    """옛 서버·옛 사용 흐름 — 안 준 칸은 폼에 싣지 않는다."""
    _registered(monkeypatch)
    sent = {}
    orig = cli.cli_request

    def spy(name, path, **kw):
        sent["data"] = (kw.get("data") or b"").decode("utf-8")
        return orig(name, path, **kw)
    monkeypatch.setattr(cli, "cli_request", spy)
    cli.main(["issue-new", "제목", "--size", "S"])
    assert "req=" not in sent["data"].replace("requester=", "")


def _run_new(argv, base, tmp_path, session=""):
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_SESSION_ID"}
    env.update(WATCHDOG_TOKEN="tok", WATCHDOG_OPS=base, WATCHDOG_TRACKER_DB=str(tmp_path / "never.db"))
    if session:
        env["CLAUDE_CODE_SESSION_ID"] = session
    return subprocess.run([os.path.join(ROOT, "bin", "issue-new"), *argv], env=env,
                          capture_output=True, text=True, timeout=60)


@pytest.fixture
def _token(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")


def test_issue_new_without_env_is_not_gated(_token, tmp_path):
    """사람 터미널·스크립트(세션 id 없음)의 `issue-new` 는 요건을 묻지 않는다."""
    conn = tracker.connect()
    tracker.create(conn, "열린 요건", size="M", is_req=1)
    conn.close()
    with LiveConsole() as c:
        p = _run_new(["제목", "--size", "S"], c.base, tmp_path)
    assert p.returncode == 0, p.stderr
    assert p.stdout.startswith("#")


def test_cli_req_refusal_lists_one_per_line(_token, tmp_path):
    conn = tracker.connect()
    a = tracker.create(conn, "첫 요건", size="M", is_req=1)
    b = tracker.create(conn, "둘째 요건", size="M", is_req=1)
    n = conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]
    conn.close()
    with LiveConsole() as c:
        p = _run_new(["제목", "--size", "S"], c.base, tmp_path, session="ffff0000-aaaa-bbbb")
    assert p.returncode == 1 and p.stdout == ""
    assert "--req" in p.stderr and "‖" not in p.stderr
    assert f"열린 요건:\n  #{b} 둘째 요건\n  #{a} 첫 요건" in p.stderr
    conn = tracker.connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == n
    finally:
        conn.close()


def test_cli_req_none_and_new_pass_for_an_unbound_session(_token, tmp_path):
    conn = tracker.connect()
    r = tracker.create(conn, "요건", size="M", is_req=1)
    conn.close()
    with LiveConsole() as c:
        # `--repo` — 묶이지 않은 세션은 저장소도 묻는다(이슈 #2005). 여기는 요건만 잰다.
        none = _run_new(["제목 하나", "--size", "S", "--req", "none", "--repo", "claude"], c.base, tmp_path,
                        session="ffff0000-aaaa")
        num = _run_new(["제목 둘", "--size", "S", "--req", str(r), "--repo", "claude"], c.base, tmp_path,
                       session="ffff0000-aaaa")
        new = _run_new(["제목 셋", "--req", "new", "--repo", "claude"], c.base, tmp_path, session="ffff0000-aaaa")
        bad = _run_new(["제목 넷", "--size", "S", "--req", "99999"], c.base, tmp_path, session="ffff0000-aaaa")
    assert none.returncode == num.returncode == new.returncode == 0, (none.stderr, num.stderr, new.stderr)
    assert bad.returncode == 1 and "99999" in bad.stderr
    conn = tracker.connect()
    try:
        rows = {x["title"]: x for x in conn.execute("SELECT * FROM issue")}
    finally:
        conn.close()
    assert (rows["제목 하나"]["is_req"], rows["제목 하나"]["req_id"]) == (0, None)
    assert (rows["제목 둘"]["is_req"], rows["제목 둘"]["req_id"]) == (0, r)
    assert (rows["제목 셋"]["is_req"], rows["제목 셋"]["req_id"]) == (1, None)


# ── --repo(이슈 #1709) ─────────────────────────────────────────────────────
# 이슈가 속한 저장소를 태그 `repo:<키>` 로 단다 — 발사 자리와 push 깨움이 그 저장소를 따른다(`repos.repo_key_for`).
# 기본값은 없다: cwd 로 추정하면 머지 큐 오판별(큐 1426)과 같은 구멍이다.

def _form_of(monkeypatch, argv):
    """등록 폼 본문을 사전으로 — 등록 POST 만 잡는다."""
    posts = _register_capturing(monkeypatch)
    cli.main(argv)
    import urllib.parse
    forms = [dict(urllib.parse.parse_qsl(body)) for url, body in posts if url.endswith("/issues/new")]
    assert len(forms) == 1, posts
    return forms[0]


def test_split_repo_reads_the_key_and_leaves_value_slots_alone():
    assert cli.split_repo(["제목", "--repo", "claude", "--size", "S"]) == (["제목", "--size", "S"], "claude", "")
    assert cli.split_repo(["제목", "--repo", " claude "])[1] == "claude"
    assert cli.split_repo(["제목", "--body", "--repo", "--size", "S"]) == (
        ["제목", "--body", "--repo", "--size", "S"], None, ""), "값 자리의 「--repo」는 떼지 않는다"
    assert cli.split_repo(["제목", "--repo"])[2] == "--repo 에 값이 없다"
    assert cli.split_repo(["제목", "--repo", " "])[2] == "--repo 에 값이 없다"
    assert cli.split_repo(["제목", "--repo", "a", "--repo", "b"])[2] == "--repo 가 둘이다"
    assert "--repo" in cli.VALUE_OPTS, "값 옵션 목록에 없으면 다른 split 이 값 자리를 플래그로 오인한다"
    assert cli.split_now(["제목", "--repo", "--now"]) == (["제목", "--repo", "--now"], False)


def test_a_repo_that_reaches_parse_args_is_loud_not_a_tag():
    assert "split_repo" in cli.parse_args(["제목", "--size", "S", "--repo", "claude"])[-1]


def test_with_repo_tag_merges_without_duplicates():
    assert cli.with_repo_tag("", "claude") == "repo:claude"
    assert cli.with_repo_tag("x", "claude") == "x,repo:claude"
    assert cli.with_repo_tag("x, repo:claude", "claude") == "x, repo:claude"
    assert cli.with_repo_tag("x", None) == "x"


def test_main_repo_becomes_a_tag(monkeypatch):
    form = _form_of(monkeypatch, ["issue-new", "제목", "--size", "S", "--repo", "claude"])
    assert form["tags"] == "repo:claude"


def test_main_repo_joins_given_tags(monkeypatch):
    form = _form_of(monkeypatch, ["issue-new", "제목", "--size", "S", "--tags", "x", "--repo", "claude"])
    assert form["tags"] == "x,repo:claude"


def test_split_repo_refuses_a_flag_as_the_key():
    """`--repo --now` 의 「--now」를 키로 받으면 등록부 없는 머신에서 `repo:--now` 태그가 붙는다(머지 전 리뷰 Minor)."""
    assert cli.split_repo(["제목", "--repo", "--now"])[2] == "--repo 에 값이 없다"


def test_main_refuses_a_repo_that_contradicts_a_repo_tag(monkeypatch):
    """`--tags repo:edge --repo claude` — `repo_key_for` 는 첫 태그를 쓰니 명시한 `--repo` 가 조용히 진다. 등록 전에 막는다."""
    posts = _register_capturing(monkeypatch)
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-new", "제목", "--size", "S", "--tags", "x,repo:edge", "--repo", "claude"])
    msg = str(e.value.code)
    assert "repo:edge" in msg and "claude" in msg, msg
    assert posts == []
    assert cli.repo_tag_conflict("x, repo:claude", "claude") == ""
    assert cli.repo_tag_conflict("repo:edge", None) == ""


def test_main_without_repo_adds_no_tag(monkeypatch):
    form = _form_of(monkeypatch, ["issue-new", "제목", "--size", "S", "--tags", "x"])
    assert form["tags"] == "x"


def test_main_refuses_an_unknown_repo_before_registering(monkeypatch):
    posts = _register_capturing(monkeypatch)
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-new", "제목", "--size", "S", "--repo", "nope"])
    msg = str(e.value.code)
    assert "nope" in msg and "claude" in msg and "edge" in msg, msg
    assert posts == []


def test_repo_none_is_the_no_repo_marker_not_an_unknown_key(monkeypatch):
    """`--repo none` 은 「저장소 없음」 표지다(이슈 #20179) — 등록 행이 없어도 모르는 키로 거절하지 않는다."""
    assert cli.repo_error("none") == ""
    assert cli.repo_error("nope").startswith("모르는 저장소다: nope")
    form = _form_of(monkeypatch, ["issue-new", "제목", "--size", "S", "--repo", "none"])
    assert form["tags"] == "repo:none"


def test_main_leaves_the_key_to_the_server_without_a_local_registry(monkeypatch):
    """등록부가 없는 머신(팀 모드 실행기)은 키를 미리 막지 않는다 — `merge-request` 와 같은 갈래."""
    import config
    monkeypatch.setattr(config, "MERGE_REPOS", {})
    form = _form_of(monkeypatch, ["issue-new", "제목", "--size", "S", "--repo", "demo"])
    assert form["tags"] == "repo:demo"



# ── 세션이 등록하는 이슈의 repo:(이슈 #2005) ─────────────────────────────────────
# 부모·묶인 이슈의 `repo:` 를 잇고, 둘 다 없으면 저장소가 둘 이상일 때 `--repo` 를 묻고 거절한다(`repos.resolve_new_repo`).

def _bound(tags="", sid="cccc2005"):
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "묶인 이슈", size="M", tags=tags)
        tracker.attach_session(conn, iid, sid, {"sid": sid + "-rest"}, origin="launch")
        return iid
    finally:
        conn.close()


def _tags_of(title):
    conn = tracker.connect()
    try:
        r = conn.execute("SELECT tags FROM issue WHERE title=?", (title,)).fetchone()
        return None if r is None else r["tags"]
    finally:
        conn.close()


def test_cli_session_inherits_the_bound_issue_repo(_token, tmp_path):
    _bound("repo:claude")
    with LiveConsole() as c:
        p = _run_new(["상속", "--size", "S", "--tags", "x"], c.base, tmp_path, session="cccc2005-aaaa")
        e = _run_new(["명시", "--size", "S", "--repo", "edge"], c.base, tmp_path, session="cccc2005-aaaa")
    assert p.returncode == e.returncode == 0, (p.stderr, e.stderr)
    assert _tags_of("상속") == "x,repo:claude"
    assert _tags_of("명시") == "repo:edge", "명시한 --repo 가 이긴다"


def test_cli_parent_tag_is_inherited(_token, tmp_path):
    conn = tracker.connect()
    par = tracker.create(conn, "부모", size="M", tags="repo:edge")
    conn.close()
    with LiveConsole() as c:
        p = _run_new(["조각", "--size", "S", "--parent", str(par)], c.base, tmp_path)
    assert p.returncode == 0, p.stderr
    assert _tags_of("조각") == "repo:edge"


def test_cli_session_bound_to_untagged_issue_is_refused_with_the_keys(_token, tmp_path):
    iid = _bound("")
    with LiveConsole() as c:
        p = _run_new(["거절", "--size", "S"], c.base, tmp_path, session="cccc2005-aaaa")
        now = _run_new(["거절 즉시", "--size", "S", "--now"], c.base, tmp_path, session="cccc2005-aaaa")
    assert p.returncode == 1 and p.stdout == "", p.stdout
    assert "--repo" in p.stderr and f"#{iid}" in p.stderr and "저장소 키: edge · claude" in p.stderr, p.stderr
    assert now.returncode == 1 and "--repo" in now.stderr, "--now 도 이 검사를 건너뛰지 않는다"
    assert _tags_of("거절") is None and _tags_of("거절 즉시") is None


def test_cli_unbound_batch_session_and_no_session_pass_untagged(_token, tmp_path):
    conn = tracker.connect()
    tracker.bg_launch_add(conn, "dddd2005", via="batch")
    conn.close()
    with LiveConsole() as c:
        b = _run_new(["배치", "--size", "S", "--req", "none"], c.base, tmp_path, session="dddd2005-aaaa")
        h = _run_new(["사람", "--size", "S"], c.base, tmp_path)
    assert b.returncode == h.returncode == 0, (b.stderr, h.stderr)
    assert _tags_of("배치") == "" and _tags_of("사람") == ""


def test_cli_single_registered_repo_passes(_token, tmp_path, monkeypatch):
    import config
    monkeypatch.delitem(config.MERGE_REPOS, "edge")
    _bound("")
    with LiveConsole() as c:
        p = _run_new(["하나", "--size", "S"], c.base, tmp_path, session="cccc2005-aaaa")
    assert p.returncode == 0, p.stderr
    assert _tags_of("하나") == ""


def test_cli_bound_issues_with_two_repos_are_refused(_token, tmp_path):
    conn = tracker.connect()
    for tags in ("repo:edge", "repo:claude"):
        i = tracker.create(conn, "승계 " + tags, size="M", tags=tags)
        tracker.attach_session(conn, i, "eeee2005", {}, origin="inherit")
    conn.close()
    with LiveConsole() as c:
        p = _run_new(["갈림", "--size", "S"], c.base, tmp_path, session="eeee2005-aaaa")
    assert p.returncode == 1 and "갈린다" in p.stderr and "--repo" in p.stderr, p.stderr
    assert _tags_of("갈림") is None


def test_cli_default_tags_survive_the_inherited_repo(_token, tmp_path):
    """폼이 태그를 안 실으면 등록 기본 태그(`issue.tags`)가 서고, 이은 `repo:` 는 그 뒤에 붙는다."""
    conn = tracker.connect()
    tracker.setting_set(conn, "issue.tags", "기본")
    conn.close()
    _bound("repo:claude")
    with LiveConsole() as c:
        p = _run_new(["기본 태그", "--size", "S"], c.base, tmp_path, session="cccc2005-aaaa")
    assert p.returncode == 0, p.stderr
    assert _tags_of("기본 태그") == "기본,repo:claude"


# ── --attach·붙지 않은 세션 안내(이슈 #2123) ─────────────────────────────────────
# 손으로 연 세션이 자기 일을 `issue-new` 로 등록하고 `issue-attach` 를 안 불러, 이어달리기 사슬 전체가
# issue_session 0행이었다. `--attach` 는 `bin/issue-attach` 와 같은 입구(`POST /issues/<N>/attach`)로 붙이고,
# 안 붙인 세션에는 stderr 한 줄로 그 길을 알린다. stdout 1행(`#<번호> <URL>`)은 어느 쪽에서도 그대로다.

SID = "3368d7d6-0000-4000-8000-000000000000"


def test_split_attach_takes_the_flag_and_leaves_value_slots_alone():
    assert cli.split_attach(["제목", "--attach", "--size", "S"]) == (["제목", "--size", "S"], True)
    assert cli.split_attach(["제목", "--size", "S"]) == (["제목", "--size", "S"], False)
    assert cli.split_attach(["제목", "--body", "--attach", "--size", "S"]) == (
        ["제목", "--body", "--attach", "--size", "S"], False), "값 자리의 「--attach」는 떼지 않는다"


@pytest.mark.parametrize("extra", [["--now"], ["--parent", "12"]])
def test_attach_with_now_or_parent_registers_nothing(monkeypatch, extra):
    posts = _register_capturing(monkeypatch)
    gets = _parent_lookup(monkeypatch, {"id": 12, "state": "open"})
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-new", "제목", "--size", "S", "--attach", *extra])
    assert "--attach" in str(e.value.code) and "등록하지 않았다" in str(e.value.code)
    assert posts == [] and gets == [], "요청 하나 없이 거절한다"


def _attach_world(monkeypatch, linked=None, attach_reply=None):
    """등록은 성공시키고, 그 뒤 `cli_request` 로 가는 붙이기·조회를 갈아 끼워 (메서드, 경로)를 모은다."""
    _register_capturing(monkeypatch)
    calls = []
    orig = cli.cli_request

    def fake(name, path, **kw):
        if path == "/issues/new" or path.startswith("/api/issues/"):   # 등록·부모 미리 보기는 그대로
            return orig(name, path, **kw)
        calls.append((kw.get("method"), path))
        if path.startswith("/api/session/"):
            if isinstance(linked, BaseException):
                raise linked
            return _Reply(json.dumps({"primary": None, "issues": linked or []}).encode("utf-8"))
        if isinstance(attach_reply, BaseException):
            raise attach_reply
        return _Reply((attach_reply or "붙였다 — #42 「제목」 · 3368d7d6 · 주 이슈 #42").encode("utf-8"))
    monkeypatch.setattr(cli, "cli_request", fake)
    return calls


def test_attach_posts_the_same_route_as_issue_attach(monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    calls = _attach_world(monkeypatch)
    cli.main(["issue-new", "제목", "--size", "S", "--attach"])
    out, err = capsys.readouterr()
    assert out == "#42 http://ops.example/issues/42\n", "stdout 은 1행 그대로"
    assert calls == [("POST", "/issues/42/attach?bg=3368d7d6&origin=attach")]
    assert "붙였다 — #42" in err
    assert "issue-launch" not in err, "자기가 붙은 일에 띄우라고 하지 않는다"
    assert "직접 할 일이면" not in err


def test_attach_without_a_session_id_keeps_the_issue_and_says_so(monkeypatch, capsys):
    calls = _attach_world(monkeypatch)
    cli.main(["issue-new", "제목", "--size", "S", "--attach"])
    out, err = capsys.readouterr()
    assert out == "#42 http://ops.example/issues/42\n"
    assert calls == [], "세션 id 가 없으면 붙이기도 조회도 하지 않는다"
    assert "CLAUDE_CODE_SESSION_ID" in err and "#42 는 등록됐다" in err


@pytest.mark.parametrize("failure", [
    cli.urllib.error.HTTPError("u", 404, "nf", {}, io.BytesIO("세션 3368d7d6 를 못 찾았다".encode("utf-8"))),
    cli.urllib.error.URLError("refused"),
])
def test_attach_refused_exits_one_with_the_retry_command(monkeypatch, capsys, failure):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    _attach_world(monkeypatch, attach_reply=failure)
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-new", "제목", "--size", "S", "--attach"])
    assert e.value.code == 1
    out, err = capsys.readouterr()
    assert out == "#42 http://ops.example/issues/42\n", "등록은 이미 사실이다"
    assert "issue-attach 42" in err and "#42 는 등록됐지만" in err


def test_unbound_session_without_attach_gets_the_hint_on_stderr(monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    calls = _attach_world(monkeypatch, linked=[])
    cli.main(["issue-new", "제목", "--size", "S"])
    out, err = capsys.readouterr()
    assert out == "#42 http://ops.example/issues/42\n"
    assert calls == [("GET", "/api/session/3368d7d6/issues")], "안내는 조회만 하고 붙이지 않는다"
    hint = [ln for ln in err.splitlines() if ln.startswith("이 세션이 직접 할 일이면: ")]
    assert len(hint) == 1 and hint[0].endswith("/issue-attach 42"), err


def test_bound_session_or_no_session_gets_no_hint(monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    _attach_world(monkeypatch, linked=[{"id": 7, "title": "x", "state": "open", "origin": "launch"}])
    cli.main(["issue-new", "제목", "--size", "S"])
    assert "직접 할 일이면" not in capsys.readouterr().err
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    calls = _attach_world(monkeypatch, linked=[])
    cli.main(["issue-new", "제목", "--size", "S"])
    assert calls == [] and "직접 할 일이면" not in capsys.readouterr().err


def test_hint_lookup_failure_is_silent_and_keeps_exit_zero(monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    _attach_world(monkeypatch, linked=cli.urllib.error.URLError("refused"))
    cli.main(["issue-new", "제목", "--size", "S"])
    out, err = capsys.readouterr()
    assert out == "#42 http://ops.example/issues/42\n" and "직접 할 일이면" not in err


def test_parent_or_now_registration_gets_no_hint(monkeypatch, capsys):
    """조각(--parent)은 이슈 조정자가, --now 는 새 세션이 띄울 일이다 — 이 세션더러 붙으라고 권하지 않는다."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    calls = _attach_world(monkeypatch, linked=[])
    _parent_lookup(monkeypatch, {"id": 12, "state": "open"})
    cli.main(["issue-new", "조각", "--size", "S", "--parent", "12"])
    monkeypatch.setattr(cli, "_spawn", lambda iid, src=None: "launched")
    cli.main(["issue-new", "즉시", "--size", "S", "--now"])
    assert calls == [] and "직접 할 일이면" not in capsys.readouterr().err


def test_help_names_attach_and_the_hint():
    assert "[--attach]" in cli.__doc__ and "[--attach]" in cli.USAGE
    assert "이 세션이 직접 할 일이면" in cli.__doc__


@pytest.fixture
def _quiet_attach(monkeypatch):
    """붙이기 입구가 세션을 찾게 한다 — 도는 세션 목록·jobs 대신(운영 자원 금지)."""
    monkeypatch.setattr(issues.claude_run, "session_meta",
                        lambda bg, agents=None, days=7: {"sid": bg + "-x", "name": "손", "started": "2026-11-27T08:00:00"})
    monkeypatch.setattr(issues.claude_run, "rename_session", lambda *a, **k: True)


def _session_rows(bg):
    conn = tracker.connect()
    try:
        return [tuple(r) for r in conn.execute(
            "SELECT issue_id, origin FROM issue_session WHERE bg_id=?", (bg,))]
    finally:
        conn.close()


def test_cli_attach_writes_one_attach_row_through_the_live_route(_token, _quiet_attach, tmp_path):
    """끝에서 끝 — 진짜 소켓의 관제소(픽스처 DB)에 `--attach` 로 등록하면 그 세션 행이 origin attach 로 남는다."""
    with LiveConsole() as c:
        plain = _run_new(["안 붙임", "--size", "S", "--req", "none", "--repo", "claude"], c.base, tmp_path,
                         session="3368d7d6-aaaa")
        p = _run_new(["붙임", "--size", "S", "--req", "none", "--repo", "claude", "--attach"], c.base, tmp_path,
                     session="3368d7d6-aaaa")
    assert plain.returncode == 0, plain.stderr
    n0 = int(plain.stdout.split()[0].lstrip("#"))
    assert plain.stderr.rstrip().endswith(f"issue-attach {n0}"), plain.stderr
    assert p.returncode == 0, p.stderr
    n = int(p.stdout.split()[0].lstrip("#"))
    assert p.stdout.count("\n") == 1
    assert "붙였다" in p.stderr and "직접 할 일이면" not in p.stderr
    assert _session_rows("3368d7d6") == [(n, "attach")]


# ── API 구동기의 상자 안(이슈 #20643) ──────────────────────────────────────

def _box(monkeypatch, body=b"added=42\n"):
    """상자의 환경과, 중계처럼 번호만 적힌 200 을 주는 오프너. 부른 주소를 돌려준다."""
    calls = []

    class _Resp:
        headers = {}

        def read(self, n=-1):
            return body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class _Opener:
        def open(self, req, timeout=None):
            calls.append(req.full_url)
            return _Resp()

    monkeypatch.setenv("WATCHDOG_DRIVER", "api")
    monkeypatch.setenv("WATCHDOG_TOKEN", "box")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "0a1b2c3d-1111-4222-8333-444455556666")
    monkeypatch.setattr(cli.urllib.request, "build_opener", lambda *a: _Opener())
    monkeypatch.setattr(cli.urllib.request, "urlopen", lambda req, **k: pytest.fail(f"등록 뒤의 부름이다: {req.full_url}"))
    return calls


def test_in_the_box_it_registers_and_stops_there(monkeypatch, capsys):
    calls = _box(monkeypatch)
    cli.main(["issue-new", "상자가 찾은 일", "--size", "S"])
    got = capsys.readouterr()
    assert got.out.strip().startswith("#42 ") and calls == ["http://ops.example/issues/new"]
    assert "사람이 관제소에서 띄운다" in got.err and "issue-launch" not in got.err and "issue-attach" not in got.err


@pytest.mark.parametrize("extra", [["--now"], ["--attach"], ["--parent", "7"], ["--owner", "claude"], ["--dep", "7"],
                                   ["--model", "opus"], ["--effort", "high"], ["--project", "x"], ["--src-mid", "c12345678"]])
def test_in_the_box_options_are_refused_before_registering(monkeypatch, extra):
    calls = _box(monkeypatch)
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-new", "제목", "--size", "S", *extra])
    assert "상자에서 못 쓴다" in str(e.value) and calls == []
